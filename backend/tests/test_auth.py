from datetime import UTC, datetime, timedelta

import httpx
import jwt
import pytest
from fastapi import FastAPI
from sqlalchemy import select, update

from support_ops.auth.passwords import hash_password
from support_ops.config import Settings
from support_ops.db.models import AuditEntry, Role, User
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
    acme = await create_org(db, "acme")
    user = await create_user(db, acme, Role.APPROVER, password_hash=hash_password(PASSWORD))

    response = await login(client, user.email.upper(), PASSWORD)
    token = response.json()["access_token"]
    me = await client.get("/v1/auth/me", headers={"Authorization": f"Bearer {token}"})

    assert response.json()["expires_in"] == 900
    assert (me.json()["email"], me.json()["role"]) == (user.email, "approver")


async def test_wrong_password_unknown_email_and_inactive_user_look_the_same(
    client: httpx.AsyncClient, db: Database
) -> None:
    acme = await create_org(db, "acme")
    hashed = hash_password(PASSWORD)
    user = await create_user(db, acme, Role.AGENT, password_hash=hashed)
    former = await create_user(db, acme, Role.AGENT, name="former", password_hash=hashed)
    async with db.org_session(acme.id) as session:
        await session.execute(update(User).where(User.id == former.id).values(is_active=False))

    responses = [
        await login(client, user.email, "wrong"),
        await login(client, "nobody@acme.example", PASSWORD),
        await login(client, former.email, PASSWORD),
    ]

    bodies = [{**response.json(), "request_id": None} for response in responses]
    assert [response.status_code for response in responses] == [401, 401, 401]
    assert bodies[0] == bodies[1] == bodies[2]
    async with db.org_session(acme.id) as session:
        audited = (await session.scalars(select(AuditEntry.action))).all()
    assert audited == ["auth.login_failed", "auth.login_failed"]


async def test_repeated_login_attempts_are_limited(
    client: httpx.AsyncClient, settings: Settings
) -> None:
    for _ in range(settings.login_attempts_per_account):
        assert (await login(client, "a@acme.example", "guess")).status_code == 401

    blocked = await login(client, "a@acme.example", "guess")

    assert blocked.status_code == 429
    assert 0 < int(blocked.headers["retry-after"]) <= 60


async def test_a_rejected_password_is_not_echoed(client: httpx.AsyncClient) -> None:
    response = await login(client, "a@acme.example", "s3cret" * 100)

    assert response.status_code == 422
    assert "s3cret" not in response.text


async def test_deactivation_applies_to_tokens_already_issued(
    client: httpx.AsyncClient, db: Database, settings: Settings
) -> None:
    acme = await create_org(db, "acme")
    user = await create_user(db, acme, Role.ADMIN)
    headers = auth_headers(settings, user)
    assert (await client.get("/v1/auth/me", headers=headers)).status_code == 200

    async with db.org_session(acme.id) as session:
        await session.execute(update(User).values(is_active=False))

    assert (await client.get("/v1/auth/me", headers=headers)).status_code == 401


@pytest.mark.parametrize("change", ["expired", "other_key", "other_audience", "no_expiry"])
async def test_bad_tokens_are_rejected(
    client: httpx.AsyncClient, db: Database, settings: Settings, change: str
) -> None:
    acme = await create_org(db, "acme")
    user = await create_user(db, acme, Role.ADMIN)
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
    assert PUBLIC < set(paths)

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
