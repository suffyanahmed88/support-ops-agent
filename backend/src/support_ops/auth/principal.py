"""The authenticated operator and what their role allows."""

import uuid
from dataclasses import dataclass

from support_ops.auth.tokens import TokenClaims
from support_ops.db.models import Role, User
from support_ops.db.session import Database
from support_ops.errors import AuthenticationError

# Each role includes everything the previous one may do.
_RANK = {Role.VIEWER: 0, Role.AGENT: 1, Role.APPROVER: 2, Role.ADMIN: 3}


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    org_id: uuid.UUID
    role: Role

    def has(self, role: Role) -> bool:
        return _RANK[self.role] >= _RANK[role]


async def load_principal(db: Database, claims: TokenClaims) -> Principal:
    async with db.org_session(claims.org_id) as session:
        user = await session.get(User, claims.user_id)
    if user is None or not user.is_active:
        raise AuthenticationError("This account is not active.", code="invalid_token")
    return Principal(user_id=user.id, org_id=user.org_id, role=user.role)
