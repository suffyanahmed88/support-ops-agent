"""Starting runs."""

import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from support_ops.agent.states import ACTIVE_RUN_STATUSES, RunStatus
from support_ops.auth.principal import Principal
from support_ops.config import Settings
from support_ops.db.models import Run, Ticket, TicketStatus, active_run_condition
from support_ops.errors import ConflictError, NotFoundError
from support_ops.services.audit import Actor, record_audit
from support_ops.services.events import record_event


async def start_run(
    session: AsyncSession,
    principal: Principal,
    ticket_id: uuid.UUID,
    *,
    provider: str,
    settings: Settings,
) -> Run:
    """Queue a run. A unique index allows one active run per ticket, also under concurrency."""
    ticket = await session.get(Ticket, ticket_id)
    if ticket is None:
        raise NotFoundError("There is no such ticket.")
    run_id = await session.scalar(
        insert(Run)
        .values(
            id=uuid.uuid4(),
            org_id=principal.org_id,
            ticket_id=ticket.id,
            created_by=principal.user_id,
            provider=provider,
            status=RunStatus.QUEUED,
            max_steps=settings.run_max_steps,
            max_tokens=settings.run_max_tokens,
        )
        .on_conflict_do_nothing(index_elements=["ticket_id"], index_where=active_run_condition())
        .returning(Run.id)
    )
    if run_id is None:
        active = await session.scalar(
            select(Run.id).where(Run.ticket_id == ticket.id, Run.status.in_(ACTIVE_RUN_STATUSES))
        )
        raise ConflictError(
            "This ticket already has an active run.",
            code="run_already_active",
            run_id=str(active) if active else None,
        )
    run = await session.get_one(Run, run_id)
    ticket.status = TicketStatus.IN_PROGRESS
    record_event(session, run, "run.queued")
    record_audit(
        session,
        run.org_id,
        Actor.user(principal.user_id),
        "run.queued",
        ("run", run.id),
        ticket_id=str(ticket.id),
    )
    return run
