"""Executing runs.

A run advances in small transactions. Each one locks the run, checks that this worker
still holds the lease, does one thing and commits the result together with its event and
audit entry. No transaction is open during a call to the model or the payment provider.
A worker can therefore stop or
crash at any point, and the next one continues from what was committed.
"""

import asyncio
import random
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from support_ops.agent.conversation import SYSTEM_PROMPT, Turn, build_conversation
from support_ops.agent.states import (
    ACTIVE_RUN_STATUSES,
    OPEN_CALL_STATUSES,
    CallStatus,
    RunStatus,
)
from support_ops.agent.tools import (
    InvalidArgumentsError,
    Tool,
    ToolContext,
    ToolRegistry,
)
from support_ops.config import Settings
from support_ops.db.base import JsonObject
from support_ops.db.models import (
    Approval,
    ApprovalStatus,
    Run,
    RunStep,
    Ticket,
    TicketStatus,
    ToolCall,
)
from support_ops.db.session import Database
from support_ops.llm.base import (
    FinishReason,
    ModelProvider,
    ModelRejectedError,
    ModelRequest,
    ModelResponse,
    ModelUnavailableError,
)
from support_ops.logging import get_logger
from support_ops.metrics import count_finished_run, count_model_call, count_model_usage
from support_ops.payments.gateway import (
    GatewayUnavailableError,
    PaymentGateway,
    RefundRejectedError,
    RefundRequest,
)
from support_ops.policy.engine import Outcome, Read, evaluate
from support_ops.services import refunds
from support_ops.services.audit import Actor, record_audit
from support_ops.services.events import record_event
from support_ops.services.policy_rules import load_rules
from support_ops.text import storable

logger = get_logger(__name__)

# A provider may ask for a longer pause than our own backoff, but not for any length.
MAX_PROVIDER_PAUSE_SECONDS = 900.0


@dataclass(frozen=True)
class Lease:
    """The right to advance one run, valid until it expires or the run changes hands."""

    run_id: uuid.UUID
    org_id: uuid.UUID
    token: uuid.UUID


class LeaseLostError(Exception):
    """Another worker took over, so this one must stop without writing anything."""


class AgentRuntime:
    def __init__(
        self,
        db: Database,
        provider: ModelProvider,
        gateway: PaymentGateway,
        tools: ToolRegistry,
        settings: Settings,
    ) -> None:
        self._db = db
        self._provider = provider
        self._gateway = gateway
        self._tools = tools
        self._settings = settings

    async def drive(self, lease: Lease, should_stop: Callable[[], bool] = lambda: False) -> None:
        """Advance a run until it ends, pauses, or ``should_stop`` asks to hand it back."""
        with structlog.contextvars.bound_contextvars(run_id=str(lease.run_id)):
            try:
                while not should_stop():
                    if not await self._advance(lease):
                        return
                await self._release(lease)
            except LeaseLostError:
                logger.warning("run.lease_lost")

    async def _advance(self, lease: Lease) -> bool:
        """Do the next thing. Returns whether the run can continue right away."""
        async with self._locked(lease) as (session, run):
            if run.recoveries > self._settings.max_recoveries:
                await self._fail(session, run, "crashed_repeatedly")
                return False
            call = await session.scalar(
                select(ToolCall)
                .where(ToolCall.run_id == run.id, ToolCall.status.in_(OPEN_CALL_STATUSES))
                .order_by(ToolCall.position)
                .limit(1)
            )
            refund = None
            if call is not None and call.status is CallStatus.EXECUTING:
                refund = await refunds.pending_request(session, call.id)
            elif call is not None:
                await self._handle_call(session, run, call)
                return run.status is RunStatus.RUNNING
            elif run.steps_used >= run.max_steps:
                await self._fail(session, run, "step_budget_exhausted")
                return False
            else:
                affordable = await self._build_request(session, run)
                if affordable is None:
                    await self._fail(session, run, "token_budget_exhausted")
                    return False
                request = affordable
        if call is not None and refund is not None:
            return await self._send_refund(lease, call.id, refund)
        return await self._take_model_turn(lease, request)

    @asynccontextmanager
    async def _locked(self, lease: Lease) -> AsyncIterator[tuple[AsyncSession, Run]]:
        """A transaction that holds the run and renews the lease.

        Comparing the token is what makes this safe. A worker that was suspended for longer
        than its lease finds another token here and cannot overwrite its successor's work.
        """
        async with self._db.org_session(lease.org_id) as session:
            run = await session.scalar(select(Run).where(Run.id == lease.run_id).with_for_update())
            if run is None or run.lease_token != lease.token:
                raise LeaseLostError
            run.lease_expires_at = func.now() + timedelta(seconds=self._settings.lease_seconds)
            yield session, run
        # After the commit, so that nothing is counted that did not happen.
        if run.status not in ACTIVE_RUN_STATUSES:
            count_finished_run(run.status, run.stop_reason)

    async def _release(self, lease: Lease) -> None:
        async with self._locked(lease) as (_, run):
            run.move_to(RunStatus.QUEUED)
        logger.info("run.released")

    # Model turns

    async def _build_request(self, session: AsyncSession, run: Run) -> ModelRequest | None:
        """The next request, or None if the budget cannot pay for it."""
        ticket = await session.get_one(Ticket, run.ticket_id)
        steps = (
            await session.scalars(
                select(RunStep)
                .where(RunStep.run_id == run.id)
                .order_by(RunStep.position)
                .options(undefer(RunStep.provider_state))
            )
        ).all()
        # A conversation grows, so the next prompt will be about as long as the last or longer.
        if steps and steps[-1].input_tokens >= _tokens_left(run):
            return None
        calls: dict[uuid.UUID, list[ToolCall]] = {}
        for call in await session.scalars(
            select(ToolCall).where(ToolCall.run_id == run.id).order_by(ToolCall.position)
        ):
            calls.setdefault(call.step_id, []).append(call)
        return ModelRequest(
            system=SYSTEM_PROMPT,
            tools=self._tools.specs,
            messages=build_conversation(
                ticket,
                [Turn(step, calls.get(step.id, ())) for step in steps],
                max_result_chars=self._settings.max_tool_result_chars,
                max_context_chars=self._settings.max_context_chars,
            ),
            max_output_tokens=min(self._settings.max_output_tokens, _tokens_left(run)),
        )

    async def _take_model_turn(self, lease: Lease, request: ModelRequest) -> bool:
        try:
            async with asyncio.timeout(self._settings.model_timeout_seconds):
                response = await self._provider.generate(request)
        except TimeoutError:
            logger.warning("model.timeout")
            count_model_call(self._provider.name, "timeout")
            async with self._locked(lease) as (session, run):
                await self._retry_later(session, run, ModelUnavailableError.reason)
            return False
        except ModelUnavailableError as error:
            logger.warning("model.unavailable", reason=error.reason, error=str(error))
            count_model_call(self._provider.name, error.reason)
            async with self._locked(lease) as (session, run):
                await self._retry_later(session, run, error.reason, error.retry_after)
            return False
        except ModelRejectedError as error:
            logger.warning("model.rejected", reason=error.reason, error=str(error))
            count_model_call(self._provider.name, error.reason)
            async with self._locked(lease) as (session, run):
                await self._fail(session, run, error.reason)
            return False

        # Before recording the turn: the call has been paid for even if that fails.
        usage = response.usage
        count_model_call(self._provider.name, "ok")
        count_model_usage(
            self._provider.name, usage.input_tokens, usage.output_tokens, response.cost_usd
        )
        async with self._locked(lease) as (session, run):
            await self._record_turn(session, run, response)
            return run.status is RunStatus.RUNNING

    async def _record_turn(self, session: AsyncSession, run: Run, response: ModelResponse) -> None:
        step = RunStep(
            id=uuid.uuid4(),
            org_id=run.org_id,
            run_id=run.id,
            position=run.steps_used,
            text=storable(response.text),
            provider=self._provider.name,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            cache_read_tokens=response.usage.cache_read_tokens,
            cache_write_tokens=response.usage.cache_write_tokens,
            cost_usd=response.cost_usd,
            provider_state=response.state,
        )
        session.add(step)
        await session.flush()
        run.steps_used += 1
        run.input_tokens += response.usage.input_tokens
        run.output_tokens += response.usage.output_tokens
        if run.cost_usd is None or response.cost_usd is None:
            run.cost_usd = None
        else:
            run.cost_usd += response.cost_usd
        run.retries = 0
        record_event(
            session,
            run,
            "model.responded",
            step=step.position,
            text=step.text,
            tools=[_tool_name(call.name) for call in response.tool_calls],
            input_tokens=step.input_tokens,
            output_tokens=step.output_tokens,
        )
        if response.finish_reason is FinishReason.TRUNCATED:
            await self._fail(session, run, "model_output_truncated")
            return
        if response.finish_reason is FinishReason.REFUSED:
            await self._fail(session, run, "model_refused")
            return
        if not response.tool_calls:
            await self._complete(session, run, step.text)
            return

        first = await session.scalar(
            select(func.count()).select_from(ToolCall).where(ToolCall.run_id == run.id)
        )
        for index, proposed in enumerate(response.tool_calls):
            call = ToolCall(
                id=uuid.uuid4(),
                org_id=run.org_id,
                run_id=run.id,
                step_id=step.id,
                position=(first or 0) + index,
                tool_name=_tool_name(proposed.name),
                arguments=storable(proposed.arguments),
                status=CallStatus.PROPOSED,
            )
            session.add(call)
            if index >= self._settings.max_calls_per_step:
                _finish_call(
                    session,
                    run,
                    call,
                    CallStatus.INVALID,
                    {"error": f"At most {self._settings.max_calls_per_step} calls per turn."},
                )
        await session.flush()
        # Usage is only known afterwards, so one response can overshoot the budget. Nothing
        # it asked for is carried out.
        if _tokens_left(run) <= 0:
            await self._fail(session, run, "token_budget_exhausted")

    # Tool calls

    async def _handle_call(self, session: AsyncSession, run: Run, call: ToolCall) -> None:
        """Validate, authorise and execute one call in a single transaction.

        Authorisation always happens here, immediately before execution and whether or not
        a person approved the call, so an approval never outlives the facts it relied on.
        """
        approval = await session.scalar(select(Approval).where(Approval.tool_call_id == call.id))
        approved = approval is not None and approval.status is ApprovalStatus.APPROVED
        raw = approval.final_arguments if approval is not None and approved else call.arguments
        tool = self._tools.get(call.tool_name)
        if tool is None:
            await self._reject_invalid(session, run, call, [f"There is no tool {call.tool_name}."])
            return
        try:
            arguments = tool.parse(raw)
        except InvalidArgumentsError as error:
            await self._reject_invalid(session, run, call, error.problems)
            return
        run.consecutive_invalid_calls = 0

        ticket = await session.get_one(Ticket, run.ticket_id)
        rules = await load_rules(session)
        context = ToolContext(session, run, ticket, call.id, rules)
        action = await tool.describe(context, arguments)
        decision = evaluate(action, rules)
        call.policy_outcome, call.policy_rule = decision.outcome.value, decision.rule
        record_event(
            session,
            run,
            "policy.decided",
            call_id=str(call.id),
            tool=call.tool_name,
            outcome=decision.outcome.value,
            rule=decision.rule,
            human_approved=approved,
        )

        def audit(action_name: str) -> None:
            if not isinstance(action, Read):
                record_audit(
                    session,
                    run.org_id,
                    Actor.agent(run.id),
                    action_name,
                    ("tool_call", call.id),
                    tool=call.tool_name,
                    arguments=raw,
                    rule=decision.rule,
                    approval_id=str(approval.id) if approval else None,
                )

        if decision.outcome is Outcome.DENY:
            audit("action.denied")
            _finish_call(
                session, run, call, CallStatus.DENIED, {"error": f"Refused: {decision.reason}"}
            )
        elif decision.outcome is Outcome.NEEDS_APPROVAL and not approved:
            audit("action.held_for_approval")
            self._request_approval(session, run, call, decision.reason)
        else:
            # Otherwise the model would tell the customer about what it proposed.
            edit = {"changed_by_a_person": raw} if approval is not None and approval.edited else {}
            status = await self._execute(session, run, call, tool, context, arguments, edit)
            audit(f"action.{status.value}")

    async def _execute(
        self,
        session: AsyncSession,
        run: Run,
        call: ToolCall,
        tool: Tool[Any],
        context: ToolContext,
        arguments: Any,
        edit: JsonObject,
    ) -> CallStatus:
        try:
            # The savepoint undoes a half-finished tool while keeping the record of the call.
            async with session.begin_nested():
                result = await tool.execute(context, arguments)
            if result is None:
                call.move_to(CallStatus.EXECUTING)
                record_event(
                    session, run, "tool.executing", call_id=str(call.id), tool=call.tool_name
                )
                return CallStatus.EXECUTING
            status, result = CallStatus.SUCCEEDED, result | edit
        except DBAPIError as error:
            if error.connection_invalidated:
                raise
            logger.exception("tool.failed", tool=call.tool_name)
            status, result = CallStatus.FAILED, {"error": "The tool failed and changed nothing."}
        _finish_call(session, run, call, status, result)
        return status

    async def _send_refund(self, lease: Lease, call_id: uuid.UUID, request: RefundRequest) -> bool:
        """Carry out a refund that is already authorised and recorded.

        Reached directly after ``_execute``, and again after a crash or an unclear answer.
        Repeating it is safe because the idempotency key never changes.
        """
        receipt = None
        try:
            async with asyncio.timeout(self._settings.gateway_timeout_seconds):
                receipt = await self._gateway.refund(request)
        except RefundRejectedError as error:
            logger.warning("refund.rejected", error=str(error))
        except (GatewayUnavailableError, TimeoutError) as error:
            logger.warning("refund.outcome_unknown", error=type(error).__name__)
            async with self._locked(lease) as (session, run):
                await self._retry_later(session, run, "refund_outcome_unknown")
            return False

        async with self._locked(lease) as (session, run):
            call = await session.get_one(ToolCall, call_id)
            result: JsonObject
            if receipt is None:
                await refunds.fail(session, call_id)
                status, result = CallStatus.FAILED, {"error": "The payment provider refused."}
            else:
                result = await refunds.succeed(session, call_id, receipt.reference)
                status = CallStatus.SUCCEEDED
            run.retries = 0
            _finish_call(session, run, call, status, result)
            record_audit(
                session,
                run.org_id,
                Actor.agent(run.id),
                f"refund.{status.value}",
                ("tool_call", call_id),
                order_number=request.order_number,
                amount_cents=request.amount_cents,
                gateway_reference=receipt.reference if receipt else None,
            )
        return True

    async def _reject_invalid(
        self, session: AsyncSession, run: Run, call: ToolCall, problems: list[str]
    ) -> None:
        """Tell the model what was wrong so it can correct itself, but not forever."""
        _finish_call(
            session, run, call, CallStatus.INVALID, {"error": "Invalid call.", "problems": problems}
        )
        run.consecutive_invalid_calls += 1
        if run.consecutive_invalid_calls >= self._settings.max_consecutive_invalid_calls:
            await self._fail(session, run, "too_many_invalid_calls")

    def _request_approval(
        self, session: AsyncSession, run: Run, call: ToolCall, reason: str
    ) -> None:
        approval = Approval(
            id=uuid.uuid4(),
            org_id=run.org_id,
            run_id=run.id,
            tool_call_id=call.id,
            status=ApprovalStatus.PENDING,
            reason=reason,
        )
        session.add(approval)
        call.move_to(CallStatus.AWAITING_APPROVAL)
        run.move_to(RunStatus.AWAITING_APPROVAL)
        record_event(
            session,
            run,
            "approval.requested",
            approval_id=str(approval.id),
            call_id=str(call.id),
            tool=call.tool_name,
            reason=reason,
        )

    # Endings

    async def _retry_later(
        self, session: AsyncSession, run: Run, reason: str, pause_seconds: float | None = None
    ) -> None:
        """Requeue with exponential backoff, or give up. ``pause_seconds`` can only lengthen it."""
        run.retries += 1
        if run.retries > self._settings.max_retries:
            await self._fail(session, run, reason)
            return
        backoff = self._settings.retry_base_seconds * 2 ** (run.retries - 1)
        # Jitter keeps runs that failed together from retrying together.
        delay = backoff * random.uniform(0.5, 1)  # noqa: S311
        delay = max(delay, min(pause_seconds or 0, MAX_PROVIDER_PAUSE_SECONDS))
        run.available_at = func.now() + timedelta(seconds=delay)
        run.move_to(RunStatus.QUEUED)
        record_event(session, run, "run.retry_scheduled", reason=reason, attempt=run.retries)

    async def _complete(self, session: AsyncSession, run: Run, summary: str) -> None:
        run.move_to(RunStatus.COMPLETED)
        run.finished_at = func.now()
        run.summary = summary
        await self._leave_to_human_if_unhandled(session, run)
        record_event(session, run, "run.completed", summary=summary)
        record_audit(session, run.org_id, Actor.agent(run.id), "run.completed", ("run", run.id))

    async def _fail(self, session: AsyncSession, run: Run, reason: str) -> None:
        for call in await session.scalars(
            select(ToolCall).where(
                ToolCall.run_id == run.id, ToolCall.status.in_(OPEN_CALL_STATUSES)
            )
        ):
            if call.status is CallStatus.EXECUTING:
                await refunds.abandon(session, call.id)
                _finish_call(
                    session, run, call, CallStatus.UNRESOLVED, {"error": "The outcome is unknown."}
                )
                record_audit(
                    session,
                    run.org_id,
                    Actor.agent(run.id),
                    "refund.unresolved",
                    ("tool_call", call.id),
                )
            else:
                _finish_call(
                    session, run, call, CallStatus.SKIPPED, {"error": "The run has ended."}
                )
        run.move_to(RunStatus.FAILED)
        run.finished_at = func.now()
        run.stop_reason = reason
        await self._leave_to_human_if_unhandled(session, run)
        record_event(session, run, "run.failed", reason=reason)
        record_audit(
            session, run.org_id, Actor.agent(run.id), "run.failed", ("run", run.id), reason=reason
        )
        logger.warning("run.failed", reason=reason)

    async def _leave_to_human_if_unhandled(self, session: AsyncSession, run: Run) -> None:
        """A run that neither replied nor escalated must not leave the ticket unattended."""
        ticket = await session.get_one(Ticket, run.ticket_id)
        if ticket.status is TicketStatus.IN_PROGRESS:
            ticket.status = TicketStatus.NEEDS_HUMAN


def _tokens_left(run: Run) -> int:
    return run.max_tokens - run.input_tokens - run.output_tokens


def _tool_name(name: str) -> str:
    return str(storable(name))[:100]


def _finish_call(
    session: AsyncSession, run: Run, call: ToolCall, status: CallStatus, result: JsonObject
) -> None:
    call.move_to(status)
    call.result = result
    call.finished_at = func.now()
    record_event(session, run, f"tool.{status.value}", call_id=str(call.id), tool=call.tool_name)
