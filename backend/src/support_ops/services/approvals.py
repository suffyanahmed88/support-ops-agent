"""A person's decision about a held action."""

import uuid
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from support_ops.agent.states import CallStatus, RunStatus
from support_ops.agent.tools import InvalidArgumentsError, ToolContext, ToolRegistry
from support_ops.auth.principal import Principal
from support_ops.db.base import JsonObject
from support_ops.db.models import Approval, ApprovalStatus, Role, Run, Ticket, ToolCall
from support_ops.errors import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    UnprocessableError,
)
from support_ops.policy.engine import Outcome, evaluate
from support_ops.services.audit import Actor, record_audit
from support_ops.services.events import record_event
from support_ops.services.policy_rules import load_rules


@dataclass(frozen=True)
class ApprovalDecision:
    verdict: Literal["approve", "reject"]
    note: str | None = None
    # Replaces the model's arguments. Only valid when approving.
    edited_arguments: JsonObject | None = None


async def decide(
    session: AsyncSession,
    principal: Principal,
    tools: ToolRegistry,
    approval_id: uuid.UUID,
    decision: ApprovalDecision,
) -> tuple[Approval, ToolCall]:
    """Record a decision and queue the run again. The first decision wins.

    The run is locked before the approval is read, in the same order as the runtime does
    it. A second approver waits here and then finds the approval already decided.
    """
    if not principal.has(Role.APPROVER):
        raise PermissionDeniedError("Only an approver can decide.")
    run_id = await session.scalar(select(Approval.run_id).where(Approval.id == approval_id))
    if run_id is None:
        raise NotFoundError("There is no such approval.")
    run = (await session.scalars(select(Run).where(Run.id == run_id).with_for_update())).one()
    approval = await session.get_one(Approval, approval_id)
    if approval.status is not ApprovalStatus.PENDING:
        raise ConflictError(
            "Someone has already decided this.",
            code="already_decided",
            decision=approval.status.value,
            decided_by=str(approval.decided_by),
        )
    call = await session.get_one(ToolCall, approval.tool_call_id)

    if decision.verdict == "approve":
        edited = decision.edited_arguments is not None
        arguments = decision.edited_arguments if edited else call.arguments
        await _check(session, tools, run, call, arguments)
        approval.status = ApprovalStatus.APPROVED
        approval.final_arguments = arguments
        approval.edited = edited and arguments != call.arguments
        call.move_to(CallStatus.APPROVED)
    else:
        approval.status = ApprovalStatus.REJECTED
        call.move_to(CallStatus.REJECTED)
        call.result = {"error": "A person rejected this action.", "note": decision.note}
        call.finished_at = func.now()
    approval.decided_by = principal.user_id
    approval.decided_at = func.now()
    approval.note = decision.note

    run.move_to(RunStatus.QUEUED)
    run.available_at = func.now()
    record_event(
        session,
        run,
        "approval.decided",
        approval_id=str(approval.id),
        call_id=str(call.id),
        decision=approval.status.value,
        edited=approval.edited,
        decided_by=str(principal.user_id),
    )
    record_audit(
        session,
        run.org_id,
        Actor.user(principal.user_id),
        f"approval.{approval.status.value}",
        ("approval", approval.id),
        tool=call.tool_name,
        proposed_arguments=call.arguments,
        final_arguments=approval.final_arguments,
        note=decision.note,
    )
    await session.flush()
    await session.refresh(approval)
    return approval, call


async def _check(
    session: AsyncSession, tools: ToolRegistry, run: Run, call: ToolCall, arguments: Any
) -> None:
    """Tell the approver now if this could not be executed.

    This is feedback, not the safeguard: the runtime repeats the same checks in the
    transaction that executes the action.
    """
    tool = tools.get(call.tool_name)
    if tool is None:
        raise UnprocessableError("This tool no longer exists.", code="unknown_tool")
    try:
        parsed = tool.parse(arguments)
    except InvalidArgumentsError as error:
        raise UnprocessableError(
            "The arguments are not valid.", code="invalid_arguments", problems=error.problems
        ) from error
    rules = await load_rules(session)
    ticket = await session.get_one(Ticket, run.ticket_id)
    action = await tool.describe(ToolContext(session, run, ticket, call.id, rules), parsed)
    decision = evaluate(action, rules)
    if decision.outcome is Outcome.DENY:
        raise UnprocessableError(
            f"The policy does not allow this: {decision.reason}",
            code="denied_by_policy",
            rule=decision.rule,
        )
