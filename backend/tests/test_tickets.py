import asyncio

import httpx
import pytest

from support_ops.config import Settings
from support_ops.db.models import Role
from support_ops.db.session import Database

from .factories import Tenant, create_customer

NEW_TICKET = {
    "customer_email": "customer@customer.example",
    "subject": "Broken mug",
    "body": "My mug arrived broken.",
}


async def test_an_agent_opens_a_ticket(client: httpx.AsyncClient, org_a: Tenant) -> None:
    created = await client.post("/v1/tickets", json=NEW_TICKET, headers=org_a.headers(Role.AGENT))
    fetched = await client.get(
        f"/v1/tickets/{created.json()['id']}", headers=org_a.headers(Role.VIEWER)
    )

    assert created.status_code == 201
    assert fetched.json() == created.json()
    assert fetched.json()["status"] == "open"
    assert fetched.json()["created_at"].endswith("Z")


async def test_a_viewer_cannot_open_a_ticket(client: httpx.AsyncClient, org_a: Tenant) -> None:
    response = await client.post("/v1/tickets", json=NEW_TICKET, headers=org_a.headers(Role.VIEWER))

    assert (response.status_code, response.json()["code"]) == (403, "permission_denied")


async def test_tickets_are_invisible_to_other_organisations(
    client: httpx.AsyncClient, org_a: Tenant, org_b: Tenant
) -> None:
    created = await client.post("/v1/tickets", json=NEW_TICKET, headers=org_a.headers(Role.AGENT))

    outsider = org_b.headers(Role.ADMIN)
    fetched = await client.get(f"/v1/tickets/{created.json()['id']}", headers=outsider)
    listed = await client.get("/v1/tickets", headers=outsider)

    assert fetched.status_code == 404
    assert listed.json() == {"items": [], "next": None}


async def test_a_customer_of_another_organisation_is_unknown(
    client: httpx.AsyncClient, db: Database, org_a: Tenant, org_b: Tenant
) -> None:
    customer = await create_customer(db, org_a.org, "only-org-a")
    ticket = NEW_TICKET | {"customer_email": customer.email}

    response = await client.post("/v1/tickets", json=ticket, headers=org_b.headers(Role.AGENT))

    assert (response.status_code, response.json()["code"]) == (422, "unknown_customer")


async def test_concurrent_retries_with_one_idempotency_key_open_one_ticket(
    client: httpx.AsyncClient, org_a: Tenant
) -> None:
    headers = org_a.headers(Role.AGENT) | {"Idempotency-Key": "message-1"}

    responses = await asyncio.gather(
        *(client.post("/v1/tickets", json=NEW_TICKET, headers=headers) for _ in range(4))
    )
    different = await client.post(
        "/v1/tickets", json=NEW_TICKET | {"body": "Other"}, headers=headers
    )

    assert sorted(response.status_code for response in responses) == [200, 200, 200, 201]
    assert len({response.json()["id"] for response in responses}) == 1
    assert (different.status_code, different.json()["code"]) == (409, "idempotency_key_reused")


async def test_pages_cover_every_ticket_once(client: httpx.AsyncClient, org_a: Tenant) -> None:
    headers = org_a.headers(Role.AGENT)
    ids = [
        (await client.post("/v1/tickets", json=NEW_TICKET, headers=headers)).json()["id"]
        for _ in range(3)
    ]

    first = (await client.get("/v1/tickets?limit=2", headers=headers)).json()
    second = (
        await client.get(f"/v1/tickets?limit=2&before={first['next']}", headers=headers)
    ).json()

    assert [item["id"] for item in first["items"] + second["items"]] == ids[::-1]
    assert second["next"] is None


@pytest.mark.parametrize("query", ["limit=0", "limit=101"])
async def test_page_sizes_are_capped(client: httpx.AsyncClient, org_a: Tenant, query: str) -> None:
    response = await client.get(f"/v1/tickets?{query}", headers=org_a.headers(Role.VIEWER))

    assert response.status_code == 422


async def test_ticket_intake_is_rate_limited_per_organisation(
    client: httpx.AsyncClient, org_a: Tenant, org_b: Tenant, settings: Settings
) -> None:
    headers = org_a.headers(Role.AGENT) | {"Idempotency-Key": "same"}
    for _ in range(settings.tickets_per_minute):
        await client.post("/v1/tickets", json=NEW_TICKET, headers=headers)

    blocked = await client.post("/v1/tickets", json=NEW_TICKET, headers=headers)
    other = await client.post("/v1/tickets", json=NEW_TICKET, headers=org_b.headers(Role.AGENT))

    assert blocked.status_code == 429
    assert other.status_code == 201


@pytest.mark.parametrize("field", ["customer_email", "subject", "body"])
async def test_characters_that_cannot_be_stored_are_refused(
    client: httpx.AsyncClient, org_a: Tenant, field: str
) -> None:
    ticket = NEW_TICKET | {field: "a\x00b"}

    response = await client.post("/v1/tickets", json=ticket, headers=org_a.headers(Role.AGENT))

    assert (response.status_code, response.json()["code"]) == (422, "invalid_request")
