"""Small builders for test data."""

import uuid
from dataclasses import dataclass

from support_ops.auth.tokens import TokenService
from support_ops.config import Settings
from support_ops.db.models import Organization, Role, User
from support_ops.db.session import Database


@dataclass(frozen=True)
class Org:
    id: uuid.UUID
    slug: str


async def create_org(db: Database, slug: str) -> Org:
    org = Organization(id=uuid.uuid4(), slug=slug, name=slug.title(), currency="USD")
    async with db.org_session(org.id) as session:
        session.add(org)
    return Org(id=org.id, slug=slug)


async def create_user(
    db: Database, org: Org, role: Role, *, name: str | None = None, password_hash: str = "unusable"
) -> User:
    name = name or role.value
    user = User(
        id=uuid.uuid4(),
        org_id=org.id,
        email=f"{name}@{org.slug}.example",
        display_name=name,
        role=role,
        password_hash=password_hash,
    )
    async with db.org_session(org.id) as session:
        session.add(user)
    return user


def auth_headers(settings: Settings, user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {TokenService(settings).issue(user.id, user.org_id)}"}
