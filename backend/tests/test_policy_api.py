from typing import Any

import httpx
import pytest
from sqlalchemy import select

from support_ops.db.models import AuditEntry, Role
from support_ops.db.session import Database

from .factories import Tenant


async def test_an_admin_changes_the_rules_and_the_change_is_audited(
    client: httpx.AsyncClient, db: Database, acme: Tenant, globex: Tenant
) -> None:
    admin = acme.headers(Role.ADMIN)
    rules = (await client.get("/v1/policy", headers=admin)).json()

    changed = await client.put(
        "/v1/policy", json=rules | {"auto_refund_limit_cents": 100}, headers=admin
    )

    assert changed.status_code == 200
    assert (await client.get("/v1/policy", headers=admin)).json() == changed.json()
    other = await client.get("/v1/policy", headers=globex.headers(Role.VIEWER))
    assert other.json()["auto_refund_limit_cents"] == 2_000
    async with db.org_session(acme.org.id) as session:
        entry = (await session.scalars(select(AuditEntry))).one()
    assert (entry.action, entry.actor_id) == ("policy.changed", acme.users[Role.ADMIN].id)
    assert entry.details["before"]["auto_refund_limit_cents"] == 2_000
    assert entry.details["after"]["auto_refund_limit_cents"] == 100


async def test_only_an_admin_changes_the_rules(client: httpx.AsyncClient, acme: Tenant) -> None:
    rules = (await client.get("/v1/policy", headers=acme.headers(Role.VIEWER))).json()

    response = await client.put("/v1/policy", json=rules, headers=acme.headers(Role.APPROVER))

    assert response.status_code == 403


@pytest.mark.parametrize(
    "change",
    [
        {"auto_refund_limit_cents": 50_001},
        {"max_refund_cents": -1},
        {"allowed_link_domains": ["com"]},
    ],
)
async def test_unsafe_rules_are_rejected(
    client: httpx.AsyncClient, acme: Tenant, change: dict[str, Any]
) -> None:
    admin = acme.headers(Role.ADMIN)
    rules = (await client.get("/v1/policy", headers=admin)).json()

    response = await client.put("/v1/policy", json=rules | change, headers=admin)

    assert response.status_code == 422
