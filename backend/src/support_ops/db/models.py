"""ORM models."""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Computed,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from support_ops.db.base import Base, CreatedAt, JsonObject, OrgScoped, str_enum


class Role(StrEnum):
    VIEWER = "viewer"
    AGENT = "agent"
    APPROVER = "approver"
    ADMIN = "admin"


class ActorType(StrEnum):
    USER = "user"
    AGENT = "agent"
    SYSTEM = "system"


class OrderStatus(StrEnum):
    PROCESSING = "processing"
    SHIPPED = "shipped"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


class TicketStatus(StrEnum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    ANSWERED = "answered"
    NEEDS_HUMAN = "needs_human"


class Organization(Base, CreatedAt):
    __tablename__ = "organizations"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    slug: Mapped[str] = mapped_column(String(60), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    currency: Mapped[str] = mapped_column(String(3))


class User(Base, OrgScoped, CreatedAt):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("org_id", "id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # Stored in lower case. Unique across organisations because login has no
    # organisation to narrow the search.
    email: Mapped[str] = mapped_column(String(254), unique=True)
    display_name: Mapped[str] = mapped_column(String(200))
    role: Mapped[Role] = mapped_column(str_enum(Role, "role"))
    password_hash: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(default=True)


class AuditEntry(Base, OrgScoped):
    """Append-only. The application role cannot update or delete, and a trigger refuses both."""

    __tablename__ = "audit_log"
    __table_args__ = (Index(None, "org_id", "id"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    occurred_at: Mapped[datetime] = mapped_column(server_default=func.now())
    actor_type: Mapped[ActorType] = mapped_column(str_enum(ActorType, "actor_type"))
    actor_id: Mapped[uuid.UUID | None]
    action: Mapped[str] = mapped_column(String(80))
    entity_type: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[uuid.UUID]
    request_id: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[JsonObject]


class Customer(Base, OrgScoped, CreatedAt):
    __tablename__ = "customers"
    __table_args__ = (UniqueConstraint("org_id", "id"), UniqueConstraint("org_id", "email"))

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(254))
    name: Mapped[str] = mapped_column(String(200))


class Order(Base, OrgScoped):
    """Amounts are integers in the minor unit of the organisation's currency."""

    __tablename__ = "orders"
    __table_args__ = (
        ForeignKeyConstraint(["org_id", "customer_id"], ["customers.org_id", "customers.id"]),
        UniqueConstraint("org_id", "id"),
        UniqueConstraint("org_id", "number"),
        Index(None, "org_id", "customer_id", "placed_at"),
        CheckConstraint("total_cents >= 0", name="total_not_negative"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    customer_id: Mapped[uuid.UUID]
    number: Mapped[str] = mapped_column(String(40))
    description: Mapped[str] = mapped_column(String(500))
    status: Mapped[OrderStatus] = mapped_column(str_enum(OrderStatus, "status"))
    total_cents: Mapped[int] = mapped_column(BigInteger)
    placed_at: Mapped[datetime]


class PolicyArticle(Base, OrgScoped):
    """Support policy written for people and the model. It informs; it does not authorise."""

    __tablename__ = "policy_articles"
    __table_args__ = (
        UniqueConstraint("org_id", "slug"),
        Index(None, "search_vector", postgresql_using="gin"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    slug: Mapped[str] = mapped_column(String(80))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    search_vector: Mapped[str] = mapped_column(
        TSVECTOR, Computed("to_tsvector('english', title || ' ' || body)", persisted=True)
    )


class Ticket(Base, OrgScoped, CreatedAt):
    __tablename__ = "tickets"
    __table_args__ = (
        ForeignKeyConstraint(["org_id", "customer_id"], ["customers.org_id", "customers.id"]),
        ForeignKeyConstraint(["org_id", "created_by"], ["users.org_id", "users.id"]),
        UniqueConstraint("org_id", "id"),
        UniqueConstraint("org_id", "idempotency_key"),
        Index(None, "org_id", "created_at", "id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    customer_id: Mapped[uuid.UUID]
    created_by: Mapped[uuid.UUID]
    # Supplied by the client so that a retried request does not open a second ticket.
    idempotency_key: Mapped[str | None] = mapped_column(String(100))
    # Untrusted text from outside the organisation.
    subject: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[TicketStatus] = mapped_column(
        str_enum(TicketStatus, "status"), default=TicketStatus.OPEN
    )
    assigned_team: Mapped[str | None] = mapped_column(String(40))
    escalation_summary: Mapped[str | None] = mapped_column(Text)


class PolicySettings(Base):
    """One row per organisation. Columns mirror ``policy.engine.Rules``."""

    __tablename__ = "policy_settings"
    __table_args__ = (
        CheckConstraint(
            "auto_refund_limit_cents >= 0 AND auto_refund_limit_cents <= max_refund_cents",
            name="limits_ordered",
        ),
        CheckConstraint(
            "refund_window_days >= 1 AND max_order_age_days >= 0 AND max_auto_replies_per_run >= 0",
            name="values_in_range",
        ),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), primary_key=True)
    auto_refund_limit_cents: Mapped[int] = mapped_column(BigInteger)
    max_refund_cents: Mapped[int] = mapped_column(BigInteger)
    refund_window_days: Mapped[int]
    max_order_age_days: Mapped[int]
    auto_reply: Mapped[bool]
    max_auto_replies_per_run: Mapped[int]
    allowed_link_domains: Mapped[list[str]] = mapped_column(ARRAY(String(253)))
