"""Short-lived signed access tokens.

A token says who the caller is, never what they may do: the role is read from the
database on every request, so a demotion or deactivation applies immediately.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt

from support_ops.config import Settings
from support_ops.errors import AuthenticationError

_ALGORITHM = "HS256"
_ISSUER = "support-ops-agent"
_AUDIENCE = "support-ops-agent/operators"


@dataclass(frozen=True)
class TokenClaims:
    user_id: uuid.UUID
    org_id: uuid.UUID
    expires_at: datetime


class TokenService:
    def __init__(self, settings: Settings) -> None:
        self._key = settings.secret_key.get_secret_value()
        self.lifetime = timedelta(minutes=settings.access_token_minutes)

    def issue(self, user_id: uuid.UUID, org_id: uuid.UUID) -> str:
        now = datetime.now(UTC)
        return jwt.encode(
            {
                "iss": _ISSUER,
                "aud": _AUDIENCE,
                "sub": str(user_id),
                "org": str(org_id),
                "iat": now,
                "exp": now + self.lifetime,
            },
            self._key,
            algorithm=_ALGORITHM,
        )

    def verify(self, token: str) -> TokenClaims:
        try:
            claims = jwt.decode(
                token,
                self._key,
                algorithms=[_ALGORITHM],
                issuer=_ISSUER,
                audience=_AUDIENCE,
                options={"require": ["exp", "iat", "sub", "org"]},
            )
            return TokenClaims(
                user_id=uuid.UUID(claims["sub"]),
                org_id=uuid.UUID(claims["org"]),
                expires_at=datetime.fromtimestamp(claims["exp"], UTC),
            )
        except (jwt.PyJWTError, ValueError, TypeError, AttributeError) as error:
            raise AuthenticationError(
                "The access token is missing, invalid or expired.", code="invalid_token"
            ) from error
