"""Request dependencies: application state, the caller, and their database session."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import HTTPConnection

from support_ops.agent.tools import ToolRegistry
from support_ops.auth.principal import Principal, load_principal
from support_ops.auth.tokens import TokenClaims, TokenService
from support_ops.config import Settings
from support_ops.db.models import Role
from support_ops.db.session import Database
from support_ops.errors import AuthenticationError, PermissionDeniedError
from support_ops.rate_limit import RateLimiter
from support_ops.services.notifications import Notifier


@dataclass(frozen=True)
class AppState:
    """Everything that lives as long as the application."""

    settings: Settings
    db: Database
    tokens: TokenService
    login_by_address: RateLimiter
    login_by_account: RateLimiter
    ticket_intake: RateLimiter
    run_starts: RateLimiter
    provider_name: str
    tools: ToolRegistry
    notifier: Notifier
    streams: asyncio.Semaphore


def get_state(connection: HTTPConnection) -> AppState:
    state: AppState = connection.app.state.support_ops
    return state


StateDep = Annotated[AppState, Depends(get_state)]

_bearer = HTTPBearer(auto_error=False)


async def get_claims(
    state: StateDep, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]
) -> TokenClaims:
    if credentials is None:
        raise AuthenticationError("Send an access token in the Authorization header.")
    return state.tokens.verify(credentials.credentials)


# Says who a token was made for. Only a role below proves that it is still valid.
ClaimsDep = Annotated[TokenClaims, Depends(get_claims)]


async def get_principal(state: StateDep, claims: ClaimsDep) -> Principal:
    return await load_principal(state.db, claims)


def _require(role: Role) -> Callable[[Principal], Awaitable[Principal]]:
    async def check(principal: Annotated[Principal, Depends(get_principal)]) -> Principal:
        if not principal.has(role):
            raise PermissionDeniedError(f"This action requires the {role.value} role.")
        return principal

    return check


Viewer = Annotated[Principal, Depends(_require(Role.VIEWER))]
Agent = Annotated[Principal, Depends(_require(Role.AGENT))]
Approver = Annotated[Principal, Depends(_require(Role.APPROVER))]
Admin = Annotated[Principal, Depends(_require(Role.ADMIN))]


async def get_session(
    state: StateDep, principal: Annotated[Principal, Depends(get_principal)]
) -> AsyncIterator[AsyncSession]:
    async with state.db.org_session(principal.org_id) as session:
        yield session


# Function scope commits before the response is sent. With the default scope a client
# could receive a success response for a transaction that then failed to commit.
SessionDep = Annotated[AsyncSession, Depends(get_session, scope="function")]


async def get_snapshot(
    state: StateDep, principal: Annotated[Principal, Depends(get_principal)]
) -> AsyncIterator[AsyncSession]:
    async with state.db.org_session(principal.org_id, snapshot=True) as session:
        yield session


# Read-only, for endpoints that build one response from several queries.
SnapshotDep = Annotated[AsyncSession, Depends(get_snapshot, scope="function")]
