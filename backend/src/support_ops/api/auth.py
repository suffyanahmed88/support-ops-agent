"""Login and the current operator."""

import uuid

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import select

from support_ops.api.deps import SessionDep, StateDep, Viewer
from support_ops.auth.passwords import verify_password
from support_ops.db.models import Role, User
from support_ops.errors import AuthenticationError
from support_ops.logging import get_logger
from support_ops.services.audit import Actor, record_audit
from support_ops.text import InputText

logger = get_logger(__name__)
router = APIRouter(prefix="/v1/auth", tags=["auth"])


class LoginRequest(BaseModel):
    email: InputText = Field(min_length=3, max_length=254)
    password: SecretStr = Field(min_length=1, max_length=200)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105
    expires_in: int


class OperatorResponse(BaseModel):
    id: uuid.UUID
    org_id: uuid.UUID
    email: str
    display_name: str
    role: Role


@router.post("/login")
async def login(body: LoginRequest, request: Request, state: StateDep) -> TokenResponse:
    email = body.email.strip().lower()
    address = request.client.host if request.client else "unknown"
    state.login_by_address.hit(address)
    # Keyed by address as well, so nobody can lock an operator out from elsewhere.
    state.login_by_account.hit((address, email))

    async with state.db.system_session() as session:
        user = await session.scalar(select(User).where(User.email == email))
    # No transaction is open while hashing, which is slow on purpose.
    password_matches = await verify_password(
        user.password_hash if user else None, body.password.get_secret_value()
    )
    succeeded = user is not None and user.is_active and password_matches
    if user is not None:
        async with state.db.org_session(user.org_id) as session:
            action = "auth.login_succeeded" if succeeded else "auth.login_failed"
            record_audit(session, user.org_id, Actor.user(user.id), action, ("user", user.id))
    if user is None or not succeeded:
        logger.info("auth.login_failed")
        raise AuthenticationError("The email or password is incorrect.", code="invalid_credentials")
    return TokenResponse(
        access_token=state.tokens.issue(user.id, user.org_id),
        expires_in=int(state.tokens.lifetime.total_seconds()),
    )


@router.get("/me")
async def me(principal: Viewer, session: SessionDep) -> OperatorResponse:
    user = await session.get_one(User, principal.user_id)
    return OperatorResponse.model_validate(user, from_attributes=True)
