"""Reading the audit log."""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import select

from support_ops.api.deps import Approver, SessionDep
from support_ops.api.pagination import Limit
from support_ops.db.models import ActorType, AuditEntry, User

router = APIRouter(prefix="/v1/audit-log", tags=["audit"])


class AuditResponse(BaseModel):
    id: int
    occurred_at: datetime
    actor_type: ActorType
    actor_id: uuid.UUID | None
    # The operator's name today. None when the agent or the system acted.
    actor_name: str | None
    action: str
    entity_type: str
    entity_id: uuid.UUID
    request_id: str | None
    details: dict[str, Any]


@router.get("")
async def list_audit_entries(
    _: Approver,
    session: SessionDep,
    before: Annotated[int | None, Query(description="Entries older than this id.")] = None,
    limit: Limit = 50,
) -> list[AuditResponse]:
    """The organisation's audit log, newest first."""
    query = (
        select(AuditEntry, User.display_name)
        .outerjoin(User, User.id == AuditEntry.actor_id)
        .order_by(AuditEntry.id.desc())
        .limit(limit)
    )
    if before is not None:
        query = query.where(AuditEntry.id < before)
    return [
        AuditResponse(
            id=entry.id,
            occurred_at=entry.occurred_at,
            actor_type=entry.actor_type,
            actor_id=entry.actor_id,
            actor_name=name,
            action=entry.action,
            entity_type=entry.entity_type,
            entity_id=entry.entity_id,
            request_id=entry.request_id,
            details=entry.details,
        )
        for entry, name in (await session.execute(query)).all()
    ]
