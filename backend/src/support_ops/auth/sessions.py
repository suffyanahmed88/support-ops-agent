"""Login sessions.

Access tokens are short-lived and can be renewed for as long as their session lasts. The
session is a database row, so logging out ends it for every token at once.
"""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from support_ops.auth.tokens import TokenClaims
from support_ops.db.models import OperatorSession, User


async def start_session(session: AsyncSession, user: User, lifetime: timedelta) -> OperatorSession:
    """Open a session for a user who has just proved their password."""
    await session.execute(
        delete(OperatorSession).where(
            OperatorSession.user_id == user.id, OperatorSession.expires_at < func.now()
        )
    )
    opened = OperatorSession(
        id=uuid.uuid4(),
        org_id=user.org_id,
        user_id=user.id,
        expires_at=datetime.now(UTC) + lifetime,
    )
    session.add(opened)
    return opened


async def find_session(
    session: AsyncSession, claims: TokenClaims
) -> tuple[User, OperatorSession] | None:
    """The operator and session behind a token, unless either is no longer valid."""
    row = (
        await session.execute(
            select(User, OperatorSession)
            .join(OperatorSession, OperatorSession.user_id == User.id)
            .where(
                OperatorSession.id == claims.session_id,
                OperatorSession.ended_at.is_(None),
                OperatorSession.expires_at > func.now(),
                User.id == claims.user_id,
                User.is_active,
            )
            # The same database session may have read these rows earlier.
            .execution_options(populate_existing=True)
        )
    ).one_or_none()
    return (row.User, row.OperatorSession) if row else None


async def end_session(session: AsyncSession, claims: TokenClaims) -> None:
    await session.execute(
        update(OperatorSession)
        .where(OperatorSession.id == claims.session_id, OperatorSession.ended_at.is_(None))
        .values(ended_at=func.now())
    )
