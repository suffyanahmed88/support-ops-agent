"""Short-lived signed tokens.

A token says who the caller is, never what they may do. The role is read from the
database on every request, and so is the login session the token belongs to, which makes
a demotion, a deactivation or a logout apply immediately.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt

from support_ops.config import Settings
from support_ops.errors import AuthenticationError

_ALGORITHM = "HS256"
_ISSUER = "support-ops-agent"
_ACCESS = "support-ops-agent/operators"
_STREAM = "support-ops-agent/run-stream"

# Long enough to open a connection with it, and little use to anyone who finds it later.
STREAM_TOKEN_LIFETIME = timedelta(seconds=30)


@dataclass(frozen=True)
class TokenClaims:
    user_id: uuid.UUID
    org_id: uuid.UUID
    session_id: uuid.UUID
    expires_at: datetime


class TokenService:
    def __init__(self, settings: Settings) -> None:
        self._key = settings.secret_key.get_secret_value()
        self._lifetime = timedelta(minutes=settings.access_token_minutes)

    def issue(
        self,
        user_id: uuid.UUID,
        org_id: uuid.UUID,
        session_id: uuid.UUID,
        *,
        session_ends_at: datetime,
    ) -> tuple[str, TokenClaims]:
        """An access token. It never outlives the login session."""
        expires_at = min(datetime.now(UTC) + self._lifetime, session_ends_at)
        claims = TokenClaims(user_id, org_id, session_id, expires_at)
        return self._encode(claims, _ACCESS, expires_at), claims

    def issue_for_stream(self, claims: TokenClaims, run_id: uuid.UUID) -> str:
        """A token that opens the event stream of one run and is good for nothing else.

        It exists for browsers: their scripts can hold this one, while the access token
        stays out of their reach. The stream itself ends when the access token would.
        """
        expires_at = min(datetime.now(UTC) + STREAM_TOKEN_LIFETIME, claims.expires_at)
        return self._encode(
            claims, _STREAM, expires_at, run=str(run_id), until=claims.expires_at.timestamp()
        )

    def verify(self, token: str) -> TokenClaims:
        return self._decode(token, [_ACCESS])

    def verify_for_stream(self, token: str, run_id: uuid.UUID) -> TokenClaims:
        """Accepts an access token too, which is what clients other than browsers use."""
        return self._decode(token, [_ACCESS, _STREAM], run_id)

    def _encode(
        self, claims: TokenClaims, audience: str, expires_at: datetime, **extra: Any
    ) -> str:
        return jwt.encode(
            {
                "iss": _ISSUER,
                "aud": audience,
                "sub": str(claims.user_id),
                "org": str(claims.org_id),
                "sid": str(claims.session_id),
                "iat": datetime.now(UTC),
                "exp": expires_at,
                **extra,
            },
            self._key,
            algorithm=_ALGORITHM,
        )

    def _decode(
        self, token: str, audiences: list[str], run_id: uuid.UUID | None = None
    ) -> TokenClaims:
        try:
            claims = jwt.decode(
                token,
                self._key,
                algorithms=[_ALGORITHM],
                issuer=_ISSUER,
                audience=audiences,
                options={"require": ["exp", "iat", "sub", "org", "sid"]},
            )
            expires_at = claims["exp"]
            if claims["aud"] == _STREAM:
                expires_at = claims["until"]
                if uuid.UUID(claims["run"]) != run_id:
                    raise ValueError("the token is for another run")
            return TokenClaims(
                user_id=uuid.UUID(claims["sub"]),
                org_id=uuid.UUID(claims["org"]),
                session_id=uuid.UUID(claims["sid"]),
                expires_at=datetime.fromtimestamp(expires_at, UTC),
            )
        except (jwt.PyJWTError, KeyError, ValueError, TypeError, AttributeError) as error:
            raise AuthenticationError(
                "The access token is missing, invalid or expired.", code="invalid_token"
            ) from error
