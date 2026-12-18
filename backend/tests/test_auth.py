from datetime import UTC, datetime, timedelta

import httpx
import jwt
import pytest
from fastapi import FastAPI
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncConnection

from support_ops.auth.passwords import hash_password
from support_ops.config import Settings
from support_ops.db.models import AuditEntry, OperatorSession, Role, User
from support_ops.db.session import Database
from support_ops.errors import RateLimitedError
from support_ops.rate_limit import RateLimiter

from .factories import auth_headers, create_org, create_user

PASSWORD = "correct horse battery staple"
PUBLIC = {"/healthz", "/readyz", "/v1/auth/login"}


async def login(client: httpx.AsyncClient, email: str, password: str) -> httpx.Response:
    return await client.post("/v1/auth/login", json={"email": email, "password": password})


async def test_login_returns_a_token_that_identifies_the_operator(
    client: httpx.AsyncClient, db: Database
) -> None:
    org_a = await create_org(db, "org-a")
    user = await create_user(db, org_a, Role.APPROVER, password_hash=hash_password(PASSWORD))

    response = await login(client, user.email.upper(), PASSWORD)
    token = response.json()["access_token"]
    me = await client.get("/v1/auth/me", headers={"Authorization": f"Bearer {token}"})

    assert response.json()["expires_in"] == 900
    assert (me.json()["email"], me.json()["role"]) == (user.email, "approver")


async def test_wrong_password_unknown_email_and_inactive_user_look_the_same(
    client: httpx.AsyncClient, db: Database
) -> None:
    org_a = await create_org(db, "org-a")
    hashed = hash_password(PASSWORD)
    user = await create_user(db, org_a, Role.AGENT, password_hash=hashed)
    former = await create_user(db, org_a, Role.AGENT, name="former", password_hash=hashed)
    async with db.org_session(org_a.id) as session:
        await session.execute(update(User).where(User.id == former.id).values(is_active=False))

    responses = [
        await login(client, user.email, "wrong"),
        await login(client, "nobody@org-a.example", PASSWORD),
        await login(client, former.email, PASSWORD),
    ]

    bodies = [{**response.json(), "request_id": None} for response in responses]
    assert [response.status_code for response in responses] == [401, 401, 401]
    assert bodies[0] == bodies[1] == bodies[2]
    async with db.org_session(org_a.id) as session:
        audited = (await session.scalars(select(AuditEntry.action))).all()
    assert audited == ["auth.login_failed", "auth.login_failed"]


async def test_repeated_login_attempts_are_limited(
    client: httpx.AsyncClient, settings: Settings
) -> None:
    for _ in range(settings.login_attempts_per_account):
        assert (await login(client, "a@org-a.example", "guess")).status_code == 401

    blocked = await login(client, "a@org-a.example", "guess")

    assert blocked.status_code == 429
    assert 0 < int(blocked.headers["retry-after"]) <= 60


async def test_a_rejected_password_is_not_echoed(client: httpx.AsyncClient) -> None:
    response = await login(client, "a@org-a.example", "s3cret" * 100)

    assert response.status_code == 422
    assert "s3cret" not in response.text


async def test_deactivation_applies_to_tokens_already_issued(
    client: httpx.AsyncClient, db: Database, settings: Settings
) -> None:
    org_a = await create_org(db, "org-a")
    user = await create_user(db, org_a, Role.ADMIN)
    headers = auth_headers(settings, user)
    assert (await client.get("/v1/auth/me", headers=headers)).status_code == 200

    async with db.org_session(org_a.id) as session:
        await session.execute(update(User).values(is_active=False))

    assert (await client.get("/v1/auth/me", headers=headers)).status_code == 401


def bearer(response: httpx.Response) -> dict[str, str]:
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def test_a_token_can_be_renewed_until_the_session_ends(
    client: httpx.AsyncClient, db: Database, owner: AsyncConnection
) -> None:
    org_a = await create_org(db, "org-a")
    user = await create_user(db, org_a, Role.AGENT, password_hash=hash_password(PASSWORD))

    async def session_ends_in(seconds: int) -> None:
        ends_at = datetime.now(UTC) + timedelta(seconds=seconds)
        await owner.execute(update(OperatorSession).values(expires_at=ends_at))

    first = await login(client, user.email, PASSWORD)
    second = await client.post("/v1/auth/renew", headers=bearer(first))
    assert second.json()["expires_in"] == 900
    assert (await client.get("/v1/auth/me", headers=bearer(second))).status_code == 200

    await session_ends_in(60)
    last = await client.post("/v1/auth/renew", headers=bearer(second))
    assert 50 < last.json()["expires_in"] <= 60

    await session_ends_in(-1)
    for path in ("/v1/auth/renew", "/v1/auth/logout"):
        assert (await client.post(path, headers=bearer(last))).status_code == 401
    # The next login tidies up what has expired.
    await login(client, user.email, PASSWORD)
    assert await owner.scalar(text("SELECT count(*) FROM operator_sessions")) == 1


async def test_logging_out_ends_every_token_of_that_session_only(
    client: httpx.AsyncClient, db: Database
) -> None:
    org_a = await create_org(db, "org-a")
    user = await create_user(db, org_a, Role.AGENT, password_hash=hash_password(PASSWORD))
    laptop, phone = [await login(client, user.email, PASSWORD) for _ in range(2)]
    renewed = await client.post("/v1/auth/renew", headers=bearer(laptop))

    response = await client.post("/v1/auth/logout", headers=bearer(laptop))

    assert response.status_code == 204
    statuses = [
        (await client.get("/v1/auth/me", headers=bearer(login_))).status_code
        for login_ in (laptop, renewed, phone)
    ]
    assert statuses == [401, 401, 200]
    async with db.org_session(org_a.id) as session:
        audited = (await session.scalars(select(AuditEntry.action))).all()
    assert audited[-1] == "auth.logged_out"


@pytest.mark.parametrize("change", ["expired", "other_key", "other_audience", "no_expiry"])
async def test_bad_tokens_are_rejected(
    client: httpx.AsyncClient, db: Database, settings: Settings, change: str
) -> None:
    org_a = await create_org(db, "org-a")
    user = await create_user(db, org_a, Role.ADMIN)
    key = settings.secret_key.get_secret_value()
    claims = jwt.decode(
        auth_headers(settings, user)["Authorization"].removeprefix("Bearer "),
        key,
        algorithms=["HS256"],
        audience="support-ops-agent/operators",
    )
    if change == "expired":
        claims["exp"] = datetime.now(UTC) - timedelta(seconds=1)
    elif change == "other_key":
        key = "y" * 40
    elif change == "other_audience":
        claims["aud"] = "someone-else"
    else:
        del claims["exp"]
    token = jwt.encode(claims, key, algorithm="HS256")

    response = await client.get("/v1/auth/me", headers={"Authorization": f"Bearer {token}"})

    assert (response.status_code, response.json()["code"]) == (401, "invalid_token")


async def test_every_endpoint_needs_a_token_unless_it_is_listed_as_public(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    paths = app.openapi()["paths"]
    assert set(paths) > PUBLIC

    for path in set(paths) - PUBLIC:
        for method in paths[path]:
            response = await client.request(method, path)
            assert response.status_code == 401, f"{method} {path}"


def test_rate_limiter_resets_after_its_window_and_stays_bounded() -> None:
    now = 0.0
    limiter = RateLimiter(1, max_keys=2, clock=lambda: now)
    limiter.hit("a")
    with pytest.raises(RateLimitedError):
        limiter.hit("a")

    now = 60.0
    limiter.hit("a")
    limiter.hit("b")
    limiter.hit("c")

    assert list(limiter._windows) == ["b", "c"]
