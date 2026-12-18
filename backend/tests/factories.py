"""Small builders for test data."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from support_ops.auth.tokens import TokenService
from support_ops.config import Settings
from support_ops.db.models import (
    Customer,
    OperatorSession,
    Order,
    OrderStatus,
    Organization,
    Role,
    User,
)
from support_ops.db.session import Database
from support_ops.policy.engine import Rules
from support_ops.services.policy_rules import add_rules

RULES = Rules(
    auto_refund_limit_cents=2_000,
    refund_window_days=30,
    max_refund_cents=50_000,
    max_order_age_days=90,
    auto_reply=True,
    max_auto_replies_per_run=1,
    allowed_link_domains=frozenset({"help.example"}),
)


@dataclass(frozen=True)
class Org:
    id: uuid.UUID
    slug: str


async def create_org(db: Database, slug: str, rules: Rules = RULES) -> Org:
    org = Organization(
        id=uuid.uuid4(), slug=slug, name=slug.replace("-", " ").title(), currency="USD"
    )
    async with db.org_session(org.id) as session:
        session.add(org)
        await session.flush()
        add_rules(session, org.id, rules)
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
        await session.flush()
        # Every test user is logged in. The session shares the user's id, so that a token
        # can be made without asking the database.
        session.add(
            OperatorSession(
                id=user.id,
                org_id=org.id,
                user_id=user.id,
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            )
        )
    return user


def access_token(settings: Settings, user: User) -> str:
    ends_at = datetime.now(UTC) + timedelta(hours=1)
    token, _ = TokenService(settings).issue(user.id, user.org_id, user.id, session_ends_at=ends_at)
    return token


def auth_headers(settings: Settings, user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token(settings, user)}"}


async def create_customer(db: Database, org: Org, name: str = "customer") -> Customer:
    customer = Customer(
        id=uuid.uuid4(), org_id=org.id, name=name.title(), email=f"{name}@customer.example"
    )
    async with db.org_session(org.id) as session:
        session.add(customer)
    return customer


async def create_order(
    db: Database,
    customer: Customer,
    number: str,
    *,
    total_cents: int = 5_000,
    age: timedelta = timedelta(days=3),
) -> Order:
    order = Order(
        id=uuid.uuid4(),
        org_id=customer.org_id,
        customer_id=customer.id,
        number=number,
        description="One test item",
        status=OrderStatus.DELIVERED,
        total_cents=total_cents,
        placed_at=datetime.now(UTC) - age,
    )
    async with db.org_session(customer.org_id) as session:
        session.add(order)
    return order


@dataclass(frozen=True)
class Tenant:
    """An organisation with one operator per role, one customer and one order."""

    org: Org
    customer: Customer
    order: Order
    users: dict[Role, User]
    settings: Settings

    def headers(self, role: Role) -> dict[str, str]:
        return auth_headers(self.settings, self.users[role])


async def create_tenant(db: Database, settings: Settings, slug: str) -> Tenant:
    org = await create_org(db, slug)
    customer = await create_customer(db, org)
    return Tenant(
        org=org,
        customer=customer,
        order=await create_order(db, customer, f"{slug}-1"),
        users={role: await create_user(db, org, role) for role in Role},
        settings=settings,
    )
