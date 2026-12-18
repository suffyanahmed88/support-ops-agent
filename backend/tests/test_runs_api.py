import asyncio
from decimal import Decimal

import httpx

from support_ops.db.models import Role
from support_ops.llm.scripted import call, say

from .factories import Tenant
from .harness import Harness, RecordingProvider


async def open_ticket(client: httpx.AsyncClient, tenant: Tenant) -> str:
    response = await client.post(
        "/v1/tickets",
        json={"customer_email": tenant.customer.email, "subject": "Mug", "body": "Broken."},
        headers=tenant.headers(Role.AGENT),
    )
    ticket_id: str = response.json()["id"]
    return ticket_id


async def test_simultaneous_starts_create_one_run(client: httpx.AsyncClient, org_a: Tenant) -> None:
    url = f"/v1/tickets/{await open_ticket(client, org_a)}/runs"

    responses = await asyncio.gather(
        *(client.post(url, headers=org_a.headers(Role.AGENT)) for _ in range(4))
    )

    assert sorted(response.status_code for response in responses) == [202, 409, 409, 409]
    codes = {response.json().get("code") for response in responses if response.status_code == 409}
    assert codes == {"run_already_active"}


async def test_a_viewer_cannot_start_a_run(client: httpx.AsyncClient, org_a: Tenant) -> None:
    ticket_id = await open_ticket(client, org_a)

    response = await client.post(
        f"/v1/tickets/{ticket_id}/runs", headers=org_a.headers(Role.VIEWER)
    )

    assert response.status_code == 403


async def test_a_run_shows_every_step(
    client: httpx.AsyncClient, harness: Harness, org_a: Tenant
) -> None:
    run = await harness.play([call(("get_customer", {})), say("Done.")])
    headers = org_a.headers(Role.VIEWER)

    detail = (await client.get(f"/v1/runs/{run.id}", headers=headers)).json()
    events = (await client.get(f"/v1/runs/{run.id}/events?after=2", headers=headers)).json()
    listed = (await client.get("/v1/runs?status=completed", headers=headers)).json()

    assert [step["input_tokens"] for step in detail["steps"]] == [400, 400]
    assert detail["steps"][0]["tool_calls"][0]["policy_rule"] == "read.allowed"
    assert "provider_state" not in detail["steps"][0]
    assert (Decimal(detail["cost_usd"]), detail["steps"][0]["provider"]) == (Decimal(0), "scripted")
    assert [event["seq"] for event in events] == list(range(3, detail["last_event_seq"] + 1))
    assert [item["id"] for item in listed["items"]] == [str(run.id)]


async def test_runs_are_invisible_to_other_organisations(
    client: httpx.AsyncClient, harness: Harness, org_b: Tenant
) -> None:
    run = await harness.play([say("Done.")])
    outsider = org_b.headers(Role.ADMIN)

    assert (await client.get("/v1/runs", headers=outsider)).json()["items"] == []
    for path in (f"/v1/runs/{run.id}", f"/v1/runs/{run.id}/events"):
        assert (await client.get(path, headers=outsider)).status_code == 404
    start = await client.post(f"/v1/tickets/{run.ticket_id}/runs", headers=outsider)
    assert start.status_code == 404


async def test_a_run_can_be_read_while_a_worker_is_writing_to_it(
    client: httpx.AsyncClient, harness: Harness, org_a: Tenant
) -> None:
    """Steps and calls come from separate queries and must describe the same moment."""
    run_id = await harness.start()
    last = 8
    turns = [call(("get_customer", {}), ("list_orders", {}))] * last + [say("Done.")]
    worker = asyncio.create_task(harness.worker(RecordingProvider(turns)).run_until_idle())

    async def read_until_done() -> None:
        while not worker.done():
            response = await client.get(f"/v1/runs/{run_id}", headers=org_a.headers(Role.VIEWER))
            assert response.status_code == 200
            for step in response.json()["steps"]:
                assert len(step["tool_calls"]) == (0 if step["position"] == last else 2)

    await asyncio.gather(worker, *(read_until_done() for _ in range(4)))


async def test_a_client_can_tell_that_a_script_plays_the_model(
    client: httpx.AsyncClient, org_a: Tenant
) -> None:
    response = await client.get("/v1/environment", headers=org_a.headers(Role.VIEWER))

    assert response.json() == {
        "model_provider": "scripted",
        "model_is_scripted": True,
        "payments_are_simulated": True,
    }


async def test_a_ticket_shows_the_replies_that_were_recorded(
    client: httpx.AsyncClient, harness: Harness, org_a: Tenant
) -> None:
    run = await harness.play([call(("send_reply", {"body": "Hello Customer"})), say("Done.")])
    url = f"/v1/tickets/{run.ticket_id}"
    ticket = (await client.get(url, headers=org_a.headers(Role.VIEWER))).json()

    assert [(r["body"], r["run_id"]) for r in ticket["replies"]] == [
        ("Hello Customer", str(run.id))
    ]
