"""The append-only event feed of a run."""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from support_ops.db.models import Run, RunEvent

MAX_EVENTS_PER_READ = 100


def record_event(session: AsyncSession, run: Run, event_type: str, **data: Any) -> None:
    """Append an event. The caller must hold the row lock on ``run``.

    Because of that lock, numbers are assigned in commit order and without gaps. A reader
    that has seen event N can never later find a new event numbered N or lower.
    """
    run.last_event_seq += 1
    session.add(
        RunEvent(
            org_id=run.org_id, run_id=run.id, seq=run.last_event_seq, type=event_type, data=data
        )
    )


async def read_events(
    session: AsyncSession, run_id: uuid.UUID, *, after: int, limit: int = MAX_EVENTS_PER_READ
) -> list[RunEvent]:
    query = (
        select(RunEvent)
        .where(RunEvent.run_id == run_id, RunEvent.seq > after)
        .order_by(RunEvent.seq)
        .limit(limit)
    )
    return list(await session.scalars(query))
