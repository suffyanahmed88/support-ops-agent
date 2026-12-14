"""Writing the append-only audit log."""

import uuid
from dataclasses import dataclass
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from support_ops.db.models import ActorType, AuditEntry


@dataclass(frozen=True)
class Actor:
    """Who did something. Runs act as AGENT, identified by the run."""

    type: ActorType
    id: uuid.UUID | None = None

    @classmethod
    def user(cls, user_id: uuid.UUID) -> "Actor":
        return cls(ActorType.USER, user_id)

    @classmethod
    def agent(cls, run_id: uuid.UUID) -> "Actor":
        return cls(ActorType.AGENT, run_id)


def record_audit(
    session: AsyncSession,
    org_id: uuid.UUID,
    actor: Actor,
    action: str,
    entity: tuple[str, uuid.UUID],
    **details: Any,
) -> None:
    """Add an entry to the current transaction, so it exists exactly when the change does."""
    entity_type, entity_id = entity
    session.add(
        AuditEntry(
            org_id=org_id,
            actor_type=actor.type,
            actor_id=actor.id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            request_id=structlog.contextvars.get_contextvars().get("request_id"),
            details=details,
        )
    )
