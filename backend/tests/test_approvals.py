import asyncio
import json
import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import update

from support_ops.agent.states import CallStatus, RunStatus
from support_ops.db.models import AuditEntry, PolicySettings, Role, SandboxRefund, TicketReply
from support_ops.llm.base import ToolResultMessage
from support_ops.llm.scripted import call, say

from .factories import Tenant, auth_headers, create_user
from .harness import Harness, RecordingProvider

ARGUMENTS = {"order_number": "org-a-1", "amount_cents": 3_000, "reason": "Broken mug"}
SCRIPT = [call(("issue_refund", ARGUMENTS)), say("Finished.")]


class Held:
    """A run that waits for a decision about a refund of 30.00."""

    def __init__(self, client: httpx.AsyncClient, harness: Harness) -> None:
        self.client = client
        self.harness = harness
        self.provider = RecordingProvider(SCRIPT)
        self.run_id = uuid.UUID(int=0)
        self.approval_id = ""

    async def prepare(self) -> "Held":
        self.run_id = await self.harness.start()
        await self.resume()
        headers = self.harness.tenant.headers(Role.VIEWER)
        page = (await self.client.get("/v1/approvals?status=pending", headers=headers)).json()
        [approval] = page["items"]
        assert approval["proposed_arguments"] == ARGUMENTS
        self.approval_id = approval["id"]
        return self

    async def resume(self) -> None:
        await self.harness.worker(self.provider).run_until_idle()

    async def decide(
        self, decision: str, *, headers: dict[str, str] | None = None, **body: Any
    ) -> httpx.Response:
        return await self.client.post(
            f"/v1/approvals/{self.approval_id}/decision",
            json={"decision": decision, **body},
            headers=headers or self.harness.tenant.headers(Role.APPROVER),
        )

    async def refunds(self) -> list[int]:
        return [row.amount_cents for row in await self.harness.all(SandboxRefund)]


@pytest.fixture
async def held(client: httpx.AsyncClient, harness: Harness) -> Held:
    return await Held(client, harness).prepare()


async def test_an_approved_action_runs_and_the_run_continues(held: Held) -> None:
    response = await held.decide("approve", note="Looks right")
    assert (response.status_code, response.json()["status"]) == (200, "approved")
    assert await held.refunds() == []

    await held.resume()

    assert (await held.harness.run(held.run_id)).status is RunStatus.COMPLETED
    assert await held.refunds() == [3_000]


async def test_a_rejected_action_never_runs_and_the_model_learns_why(held: Held) -> None:
    await held.decide("reject", note="Ask for a photo first")
    await held.resume()

    assert (await held.harness.run(held.run_id)).status is RunStatus.COMPLETED
    assert [c.status for c in await held.harness.calls(held.run_id)] == [CallStatus.REJECTED]
    assert await held.refunds() == []
    told = held.provider.requests[-1].messages[-1]
    assert isinstance(told, ToolResultMessage)
    assert "Ask for a photo first" in told.content


async def test_an_edit_replaces_the_arguments_and_keeps_the_proposal(held: Held) -> None:
    edited = ARGUMENTS | {"amount_cents": 1_000}

    response = await held.decide("edit", arguments=edited)
    await held.resume()

    assert response.json()["edited"] is True
    assert response.json()["proposed_arguments"] == ARGUMENTS
    assert response.json()["final_arguments"] == edited
    assert await held.refunds() == [1_000]


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"amount_cents": 5_001}, "denied_by_policy"),
        ({"order_number": "someone-elses"}, "denied_by_policy"),
        ({"amount_cents": "3000"}, "invalid_arguments"),
        ({"approved": True}, "invalid_arguments"),
    ],
)
async def test_edited_arguments_are_checked_again(
    held: Held, change: dict[str, Any], code: str
) -> None:
    response = await held.decide("edit", arguments=ARGUMENTS | change)

    assert (response.status_code, response.json()["code"]) == (422, code)
    await held.resume()
    assert (await held.harness.run(held.run_id)).status is RunStatus.AWAITING_APPROVAL
    assert await held.refunds() == []
    # The approval is still open for a valid decision.
    assert (await held.decide("approve")).status_code == 200


async def test_the_policy_is_checked_again_when_the_action_runs(held: Held) -> None:
    """The rules become stricter after the approval and before the worker gets to it."""
    assert (await held.decide("approve")).status_code == 200
    async with held.harness.db.org_session(held.harness.tenant.org.id) as session:
        await session.execute(
            update(PolicySettings).values(auto_refund_limit_cents=0, max_refund_cents=2_999)
        )

    await held.resume()

    assert [c.status for c in await held.harness.calls(held.run_id)] == [CallStatus.DENIED]
    assert await held.refunds() == []


async def test_two_approvers_deciding_at_once_produce_one_decision(
    held: Held, org_a: Tenant
) -> None:
    second = await create_user(held.harness.db, org_a.org, Role.APPROVER, name="second")
    for_first = org_a.headers(Role.APPROVER)
    for_second = auth_headers(org_a.settings, second)
    responses = await asyncio.gather(
        held.decide("approve", headers=for_first),
        held.decide("reject", headers=for_second),
        held.decide("edit", headers=for_first, arguments=ARGUMENTS | {"amount_cents": 1}),
        held.decide("approve", headers=for_second),
    )

    winners = [r.json() for r in responses if r.status_code == 200]
    losers = [r.json() for r in responses if r.status_code == 409]
    assert (len(winners), len(losers)) == (1, 3)
    assert {loser["code"] for loser in losers} == {"already_decided"}
    assert {loser["decided_by"] for loser in losers} == {winners[0]["decided_by"]}

    await held.resume()
    final = winners[0]["final_arguments"]
    assert await held.refunds() == ([final["amount_cents"]] if final else [])
    decisions = [
        entry.action
        for entry in await held.harness.all(AuditEntry)
        if entry.entity_type == "approval"
    ]
    assert decisions == [f"approval.{winners[0]['status']}"]


@pytest.mark.parametrize("role", [Role.VIEWER, Role.AGENT])
async def test_only_approvers_decide(held: Held, org_a: Tenant, role: Role) -> None:
    response = await held.decide("approve", headers=org_a.headers(role))

    assert response.status_code == 403
    assert (await held.harness.run(held.run_id)).status is RunStatus.AWAITING_APPROVAL


async def test_another_organisation_cannot_see_or_decide(held: Held, org_b: Tenant) -> None:
    outsider = org_b.headers(Role.ADMIN)

    listed = await held.client.get("/v1/approvals", headers=outsider)
    fetched = await held.client.get(f"/v1/approvals/{held.approval_id}", headers=outsider)
    decided = await held.decide("approve", headers=outsider)

    assert listed.json()["items"] == []
    assert (fetched.status_code, decided.status_code) == (404, 404)


async def test_a_decision_needs_arguments_exactly_when_editing(held: Held) -> None:
    assert (await held.decide("edit")).status_code == 422
    assert (await held.decide("approve", arguments=ARGUMENTS)).status_code == 422


async def test_the_model_is_told_about_an_edited_reply(
    client: httpx.AsyncClient, harness: Harness
) -> None:
    held = Held(client, harness)
    held.provider = RecordingProvider(
        [call(("send_reply", {"body": "See https://evil.example"})), say("Finished.")]
    )
    held.run_id = await harness.start()
    await held.resume()
    page = await client.get("/v1/approvals", headers=harness.tenant.headers(Role.VIEWER))
    held.approval_id = page.json()["items"][0]["id"]

    await held.decide("edit", arguments={"body": "See https://help.example"})
    await held.resume()

    assert [r.body for r in await harness.all(TicketReply)] == ["See https://help.example"]
    told = held.provider.requests[-1].messages[-1]
    assert isinstance(told, ToolResultMessage)
    assert json.loads(told.content)["changed_by_a_person"] == {"body": "See https://help.example"}


async def test_an_approver_sees_the_facts_and_not_only_what_the_model_wrote(
    held: Held, org_a: Tenant
) -> None:
    url = f"/v1/approvals/{held.approval_id}"
    headers = org_a.headers(Role.VIEWER)
    shown = (await held.client.get(url, headers=headers)).json()

    assert shown["policy_rule"] == "refund.over_auto_limit"
    assert (shown["customer_name"], shown["customer_email"]) == (
        "Customer",
        "customer@customer.example",
    )
    assert (shown["ticket_subject"], shown["currency"]) == ("Help", "USD")
    assert (shown["order"]["number"], shown["order"]["total_cents"]) == ("org-a-1", 5_000)
    assert shown["order"]["refunded_cents"] == 0
    assert shown["decided_by_name"] is None

    decided = (await held.decide("approve")).json()
    await held.resume()
    shown = (await held.client.get(url, headers=headers)).json()

    assert decided["decided_by_name"] == shown["decided_by_name"] == "approver"
    assert shown["order"]["refunded_cents"] == 3_000
    for run_id, count in ((held.run_id, 1), (uuid.uuid4(), 0)):
        page = await held.client.get(f"/v1/approvals?run_id={run_id}", headers=headers)
        assert len(page.json()["items"]) == count


async def test_a_held_reply_has_no_order(
    client: httpx.AsyncClient, harness: Harness, org_a: Tenant
) -> None:
    await harness.play([call(("send_reply", {"body": "See https://evil.example"}))])
    page = (await client.get("/v1/approvals", headers=org_a.headers(Role.VIEWER))).json()

    [shown] = page["items"]
    assert (shown["policy_rule"], shown["order"]) == ("reply.unknown_link", None)


async def test_the_audit_log_shows_who_approved_what(
    held: Held, org_a: Tenant, org_b: Tenant
) -> None:
    await held.decide("approve")

    url = "/v1/audit-log"
    entries = (await held.client.get(url, headers=org_a.headers(Role.APPROVER))).json()
    foreign = (await held.client.get(url, headers=org_b.headers(Role.ADMIN))).json()
    forbidden = await held.client.get(url, headers=org_a.headers(Role.AGENT))

    assert entries[0]["action"] == "approval.approved"
    assert entries[0]["actor_id"] == str(org_a.users[Role.APPROVER].id)
    assert [entries[0]["actor_name"], entries[1]["actor_name"]] == ["approver", None]
    assert entries[0]["details"]["final_arguments"] == ARGUMENTS
    assert foreign == []
    assert forbidden.status_code == 403
