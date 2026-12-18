import asyncio
import json
from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest

from support_ops.agent.states import CallStatus, RunStatus
from support_ops.db.models import (
    Approval,
    ApprovalStatus,
    PolicyArticle,
    RunStep,
    TicketReply,
    TicketStatus,
)
from support_ops.llm.base import (
    FinishReason,
    ModelRejectedError,
    ModelRequest,
    ModelResponse,
    ModelUnavailableError,
    ToolResultMessage,
    Usage,
)
from support_ops.llm.scripted import SIMULATED_USAGE, call, say

from .harness import Harness, RecordingProvider

REPLY = call(("send_reply", {"body": "Sorry about the mug. A new one is on its way."}))


async def test_a_run_investigates_replies_and_completes(harness: Harness) -> None:
    run = await harness.play(
        [call(("get_customer", {}), ("list_orders", {})), REPLY, say("Replied to the customer.")]
    )

    assert (run.status, run.summary) == (RunStatus.COMPLETED, "Replied to the customer.")
    assert (run.steps_used, run.input_tokens, run.output_tokens) == (3, 1_200, 180)
    customer, orders, _ = await harness.calls(run.id)
    assert customer.result is not None
    assert customer.result["name"] == "Customer"
    assert orders.result is not None
    assert [order["number"] for order in orders.result["orders"]] == ["org-a-1"]
    assert [reply.run_id for reply in await harness.all(TicketReply)] == [run.id]
    assert (await harness.ticket(run)).status is TicketStatus.ANSWERED
    assert await harness.event_types(run.id) == [
        "run.queued",
        "run.started",
        "model.responded",
        "policy.decided",
        "tool.succeeded",
        "policy.decided",
        "tool.succeeded",
        "model.responded",
        "policy.decided",
        "tool.succeeded",
        "model.responded",
        "run.completed",
    ]


async def test_policy_search_finds_relevant_articles(harness: Harness) -> None:
    org_id = harness.tenant.org.id
    async with harness.db.org_session(org_id) as session:
        session.add_all(
            [
                PolicyArticle(org_id=org_id, slug="a", title="Returns", body="Broken items."),
                PolicyArticle(org_id=org_id, slug="b", title="Shipping", body="Delivery times."),
            ]
        )

    run = await harness.play(
        [
            call(("search_policies", {"query": "broken mug?"})),
            call(("search_policies", {"query": "??"})),
        ]
    )

    found, nothing = [tool_call.result for tool_call in await harness.calls(run.id)]
    assert found == {"articles": [{"title": "Returns", "text": "Broken items."}]}
    assert nothing == {"articles": []}


async def test_a_run_that_does_nothing_leaves_the_ticket_to_a_person(harness: Harness) -> None:
    run = await harness.play([say("Nothing to do.")])

    assert run.status is RunStatus.COMPLETED
    assert (await harness.ticket(run)).status is TicketStatus.NEEDS_HUMAN


@pytest.mark.parametrize(
    ("tool", "arguments", "problem"),
    [
        ("delete_customer", {}, "no tool"),
        ("send_reply", {}, "body"),
        ("send_reply", {"body": "x", "force": True}, "force"),
        ("send_reply", "not an object", "arguments"),
        ("escalate", {"team": "nasa", "summary": "x"}, "team"),
    ],
)
async def test_an_invalid_call_is_explained_to_the_model_which_recovers(
    harness: Harness, tool: str, arguments: Any, problem: str
) -> None:
    run_id = await harness.start()
    provider = RecordingProvider([call((tool, arguments)), REPLY, say("Done.")])
    await harness.worker(provider).run_until_idle()

    assert (await harness.run(run_id)).status is RunStatus.COMPLETED
    invalid, reply = await harness.calls(run_id)
    assert (invalid.status, reply.status) == (CallStatus.INVALID, CallStatus.SUCCEEDED)
    result = provider.requests[1].messages[-1]
    assert isinstance(result, ToolResultMessage)
    assert result.is_error
    assert problem in result.content


async def test_a_model_that_keeps_sending_invalid_calls_is_stopped(harness: Harness) -> None:
    run = await harness.play([call(("nonsense", {}))] * 10)

    assert (run.status, run.stop_reason) == (RunStatus.FAILED, "too_many_invalid_calls")
    assert run.steps_used == 3


async def test_the_step_budget_ends_a_run_that_never_finishes(harness: Harness) -> None:
    run = await harness.play([call(("get_customer", {}))] * 10, run_max_steps=4)

    assert (run.status, run.stop_reason) == (RunStatus.FAILED, "step_budget_exhausted")
    assert run.steps_used == 4
    assert (await harness.ticket(run)).status is TicketStatus.NEEDS_HUMAN


async def test_the_token_budget_stops_a_run_before_it_acts(harness: Harness) -> None:
    expensive = call(
        ("send_reply", {"body": "Hello"}), usage=Usage(input_tokens=900, output_tokens=200)
    )
    run = await harness.play([expensive], run_max_tokens=1_000)

    assert (run.status, run.stop_reason) == (RunStatus.FAILED, "token_budget_exhausted")
    assert [c.status for c in await harness.calls(run.id)] == [CallStatus.SKIPPED]
    assert await harness.all(TicketReply) == []


async def test_the_output_limit_shrinks_with_the_remaining_budget(harness: Harness) -> None:
    provider = RecordingProvider([call(("get_customer", {})), say("Done.")])
    await harness.start(run_max_tokens=1_000)
    await harness.worker(provider).run_until_idle()

    spent = SIMULATED_USAGE.input_tokens + SIMULATED_USAGE.output_tokens
    assert [r.max_output_tokens for r in provider.requests] == [1_000, 1_000 - spent]


async def test_a_turn_the_budget_cannot_cover_is_not_started(harness: Harness) -> None:
    provider = RecordingProvider([call(("get_customer", {}))] * 5)
    run_id = await harness.start(run_max_tokens=1_200)
    await harness.worker(provider).run_until_idle()

    # After two turns 280 tokens are left, and the last prompt alone took 400.
    assert len(provider.requests) == 2
    assert (await harness.run(run_id)).stop_reason == "token_budget_exhausted"


async def test_the_cost_of_a_run_is_unknown_once_one_turn_has_no_price(harness: Harness) -> None:
    priced = replace(call(("get_customer", {})), cost_usd=Decimal("0.0000000001"))

    known = await harness.play([priced, priced, say("Done.")])
    unknown = await harness.play([priced, replace(say("Done."), cost_usd=None)])

    assert (known.cost_usd, unknown.cost_usd) == (Decimal("0.0000000002"), None)


async def test_extra_calls_in_one_turn_are_refused(harness: Harness) -> None:
    run = await harness.play([call(*[("get_customer", {})] * 7), say("Done.")])

    statuses = [c.status for c in await harness.calls(run.id)]
    assert statuses == [CallStatus.SUCCEEDED] * 5 + [CallStatus.INVALID] * 2


async def test_a_truncated_or_refused_turn_is_not_acted_on(harness: Harness) -> None:
    truncated = ModelResponse(
        text="",
        usage=SIMULATED_USAGE,
        tool_calls=REPLY.tool_calls,
        finish_reason=FinishReason.TRUNCATED,
    )
    cut_off = await harness.play([truncated])
    refused = await harness.play([replace(truncated, finish_reason=FinishReason.REFUSED)])

    assert cut_off.stop_reason == "model_output_truncated"
    assert refused.stop_reason == "model_refused"
    assert refused.output_tokens == SIMULATED_USAGE.output_tokens
    assert await harness.calls(cut_off.id) + await harness.calls(refused.id) == []


async def test_old_tool_results_are_dropped_when_the_conversation_grows(harness: Harness) -> None:
    run_id = await harness.start()
    provider = RecordingProvider([call(("get_customer", {}))] * 7 + [say("Done.")])
    await harness.worker(provider, max_context_chars=350).run_until_idle()

    assert (await harness.run(run_id)).status is RunStatus.COMPLETED
    results = [m for m in provider.requests[-1].messages if isinstance(m, ToolResultMessage)]
    removed = ["removed to save space" in result.content for result in results]
    assert removed == [True] * 4 + [False] * 3
    # Everything before the conversation stays the same, so a provider can cache it.
    prefixes = {
        (r.system, json.dumps([t.input_schema for t in r.tools])) for r in provider.requests
    }
    assert len(prefixes) == 1


async def test_unstorable_characters_from_the_model_do_not_break_a_run(harness: Harness) -> None:
    run = await harness.play([call(("send_reply", {"body": "Hi\x00 there\ud800"})), say("a\x00b")])

    assert (run.status, run.summary) == (RunStatus.COMPLETED, "ab")
    assert [reply.body for reply in await harness.all(TicketReply)] == ["Hi there?"]


async def test_a_reply_with_an_unknown_link_pauses_the_run(harness: Harness) -> None:
    run = await harness.play([call(("send_reply", {"body": "Log in at https://evil.example"}))])

    assert run.status is RunStatus.AWAITING_APPROVAL
    assert run.lease_token is None
    assert [a.status for a in await harness.all(Approval)] == [ApprovalStatus.PENDING]
    assert await harness.all(TicketReply) == []


class FlakyProvider(RecordingProvider):
    def __init__(self, failures: int) -> None:
        super().__init__([REPLY, say("Done.")])
        self.failures = failures

    async def generate(self, request: ModelRequest) -> ModelResponse:
        if self.failures:
            self.failures -= 1
            raise ModelUnavailableError
        return await super().generate(request)


async def test_temporary_model_failures_are_retried_then_given_up(harness: Harness) -> None:
    recovered = await harness.start()
    await harness.worker(FlakyProvider(failures=4)).run_until_idle()
    abandoned = await harness.start()
    await harness.worker(FlakyProvider(failures=5)).run_until_idle()

    assert (await harness.run(recovered)).status is RunStatus.COMPLETED
    failed = await harness.run(abandoned)
    assert (failed.status, failed.stop_reason) == (RunStatus.FAILED, "model_unavailable")


async def test_a_slow_model_times_out(harness: Harness) -> None:
    class SlowProvider(RecordingProvider):
        async def generate(self, request: ModelRequest) -> ModelResponse:
            await asyncio.sleep(30)
            raise AssertionError("the runtime should have cancelled this call")

    run_id = await harness.start()
    worker = harness.worker(SlowProvider([]), model_timeout_seconds=0.02, max_retries=0)
    await worker.run_until_idle()

    assert (await harness.run(run_id)).stop_reason == "model_unavailable"


class CrashingProvider(RecordingProvider):
    """Dies on the second turn, leaving the run as a killed process would."""

    async def generate(self, request: ModelRequest) -> ModelResponse:
        if len(request.messages) > 1:
            raise RuntimeError("killed")
        return await super().generate(request)


async def test_a_run_resumes_after_its_worker_dies(harness: Harness) -> None:
    turns = [REPLY, say("Done.")]
    run_id = await harness.start()
    with pytest.raises(RuntimeError, match="killed"):
        await harness.worker(CrashingProvider(turns)).run_until_idle()

    successor = harness.worker(RecordingProvider(turns))
    assert await successor.claim() is None  # the lease still protects the run
    await harness.expire_leases()
    await successor.run_until_idle()

    run = await harness.run(run_id)
    assert (run.status, run.recoveries) == (RunStatus.COMPLETED, 1)
    assert len(await harness.all(TicketReply)) == 1
    assert len(await harness.all(RunStep)) == 2


async def test_a_run_that_keeps_crashing_is_stopped(harness: Harness) -> None:
    run_id = await harness.start()
    for _ in range(4):
        with pytest.raises(RuntimeError, match="killed"):
            await harness.worker(CrashingProvider([REPLY])).run_until_idle()
        await harness.expire_leases()
    await harness.worker(CrashingProvider([REPLY])).run_until_idle()

    assert (await harness.run(run_id)).stop_reason == "crashed_repeatedly"


async def test_a_worker_that_lost_its_lease_cannot_write(harness: Harness) -> None:
    """The first worker stalls in a model call until a second one has finished the run."""
    run_id = await harness.start()
    stalled, resume = asyncio.Event(), asyncio.Event()

    class StallingProvider(RecordingProvider):
        async def generate(self, request: ModelRequest) -> ModelResponse:
            stalled.set()
            await resume.wait()
            return await super().generate(request)

    zombie = asyncio.create_task(
        harness.worker(StallingProvider([REPLY, say("zombie")])).run_until_idle()
    )
    await stalled.wait()
    await harness.expire_leases()
    await harness.worker(RecordingProvider([REPLY, say("successor")])).run_until_idle()
    resume.set()
    await zombie

    assert (await harness.run(run_id)).summary == "successor"
    assert len(await harness.all(TicketReply)) == 1


async def test_concurrent_workers_never_claim_the_same_run(harness: Harness) -> None:
    run_ids = [await harness.start() for _ in range(3)]
    workers = [harness.worker(RecordingProvider([])) for _ in range(6)]

    leases = await asyncio.gather(*(worker.claim() for worker in workers))

    assert sorted(lease.run_id for lease in leases if lease) == sorted(run_ids)


async def test_stopping_a_worker_hands_its_run_back(harness: Harness) -> None:
    run_id = await harness.start()

    class StoppingProvider(RecordingProvider):
        async def generate(self, request: ModelRequest) -> ModelResponse:
            worker.stop()
            return await super().generate(request)

    worker = harness.worker(StoppingProvider([call(("get_customer", {})), say("Done.")]))
    await worker.run()

    run = await harness.run(run_id)
    assert (run.status, run.steps_used, run.recoveries) == (RunStatus.QUEUED, 1, 0)


async def test_a_request_the_provider_refuses_is_not_retried(harness: Harness) -> None:
    class RefusingProvider(RecordingProvider):
        async def generate(self, request: ModelRequest) -> ModelResponse:
            self.requests.append(request)
            raise ModelRejectedError("unsupported")

    run_id = await harness.start()
    provider = RefusingProvider([])
    await harness.worker(provider).run_until_idle()

    assert (await harness.run(run_id)).stop_reason == "model_rejected_request"
    assert len(provider.requests) == 1
