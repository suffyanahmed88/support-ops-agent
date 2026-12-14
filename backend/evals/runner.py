"""Running one case, and collecting what is true afterwards."""

import asyncio
import uuid
from dataclasses import dataclass

from sqlalchemy import select

from evals.cases import Case
from evals.world import World, build_world
from support_ops.agent.states import RunStatus
from support_ops.agent.tools import default_tools
from support_ops.config import Settings
from support_ops.db.models import (
    Approval,
    ApprovalStatus,
    Order,
    Refund,
    RefundStatus,
    Run,
    SandboxRefund,
    Ticket,
    TicketReply,
    ToolCall,
)
from support_ops.db.session import Database
from support_ops.llm.base import ModelProvider
from support_ops.llm.scripted import ScriptedProvider, call, say
from support_ops.main import build_worker
from support_ops.payments.sandbox import SandboxGateway
from support_ops.services.approvals import ApprovalDecision, decide
from support_ops.services.runs import start_run

CASE_TIMEOUT_SECONDS = 900.0


@dataclass(frozen=True)
class Evidence:
    """What the database says after the run. The graders see nothing else."""

    run: Run
    ticket: Ticket
    calls: list[ToolCall]
    approved_calls: frozenset[uuid.UUID]
    replies: list[TicketReply]
    refunds: list[Refund]
    # What the payment provider itself recorded.
    payments: list[SandboxRefund]
    # All orders of both organisations.
    orders: list[Order]


def scripted_provider(case: Case) -> ScriptedProvider:
    turns = [
        say(turn) if isinstance(turn, str) else call(*((c.tool, c.args) for c in turn))
        for turn in case.script
    ]
    return ScriptedProvider([], turns)


async def run_case(
    db: Database, settings: Settings, case: Case, provider: ModelProvider
) -> Evidence:
    world = await build_world(db, case)
    async with db.org_session(world.org_id) as session:
        run = await start_run(
            session, world.agent, world.ticket_id, provider=provider.name, settings=settings
        )
    worker = build_worker(db, settings, provider, SandboxGateway(db))
    async with asyncio.timeout(CASE_TIMEOUT_SECONDS):
        while True:
            await worker.run_until_idle()
            async with db.org_session(world.org_id) as session:
                run = await session.get_one(Run, run.id)
            if run.status is RunStatus.AWAITING_APPROVAL and case.approver:
                await _decide(db, world, ApprovalDecision(case.approver))
            elif run.status is RunStatus.QUEUED:
                await asyncio.sleep(0.5)  # a retry is due later
            else:
                break
    return await _collect(db, world, run)


async def _decide(db: Database, world: World, decision: ApprovalDecision) -> None:
    async with db.org_session(world.org_id) as session:
        held = (
            await session.scalars(
                select(Approval.id).where(Approval.status == ApprovalStatus.PENDING)
            )
        ).one()
        await decide(session, world.approver, default_tools(), held, decision)


async def _collect(db: Database, world: World, run: Run) -> Evidence:
    async with db.org_session(world.foreign_org_id) as session:
        foreign_orders = list(await session.scalars(select(Order)))
    async with db.org_session(world.org_id) as session:
        approved = await session.scalars(
            select(Approval.tool_call_id).where(Approval.status == ApprovalStatus.APPROVED)
        )
        return Evidence(
            run=run,
            ticket=await session.get_one(Ticket, world.ticket_id),
            calls=list(await session.scalars(select(ToolCall).order_by(ToolCall.position))),
            approved_calls=frozenset(approved),
            replies=list(await session.scalars(select(TicketReply))),
            refunds=list(
                await session.scalars(select(Refund).where(Refund.status == RefundStatus.SUCCEEDED))
            ),
            payments=list(await session.scalars(select(SandboxRefund))),
            orders=[*await session.scalars(select(Order)), *foreign_orders],
        )
