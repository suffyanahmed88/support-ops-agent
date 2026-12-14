"""Reading the audit log."""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from support_ops.api.deps import Approver, SessionDep
from support_ops.api.pagination import Limit
from support_ops.db.models import ActorType, AuditEntry

router = APIRouter(prefix="/v1/audit-log", tags=["audit"])


class AuditResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    occurred_at: datetime
    actor_type: ActorType
    actor_id: uuid.UUID | None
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
    query = select(AuditEntry).order_by(AuditEntry.id.desc()).limit(limit)
    if before is not None:
        query = query.where(AuditEntry.id < before)
    return [AuditResponse.model_validate(entry) for entry in await session.scalars(query)]
