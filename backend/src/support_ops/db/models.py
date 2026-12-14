"""ORM models."""

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    Computed,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Numeric,
    String,
    Text,
    TextClause,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from support_ops.agent.states import (
    ACTIVE_RUN_STATUSES,
    CALL_TRANSITIONS,
    RUN_TRANSITIONS,
    CallStatus,
    RunStatus,
    check_transition,
)
from support_ops.db.base import Base, CreatedAt, JsonObject, OrgScoped, str_enum

PROVIDER_NAME_LENGTH = 120
COST = Numeric(16, 10)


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


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class RefundStatus(StrEnum):
    PENDING = "pending"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    UNRESOLVED = "unresolved"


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


class OperatorSession(Base, OrgScoped, CreatedAt):
    """One login. Expired rows are removed when the same user logs in again."""

    __tablename__ = "operator_sessions"
    __table_args__ = (
        ForeignKeyConstraint(["org_id", "user_id"], ["users.org_id", "users.id"]),
        Index(None, "user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID]
    expires_at: Mapped[datetime]
    # Set by logging out.
    ended_at: Mapped[datetime | None]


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
        # The last line of defence against refunding more than was paid.
        CheckConstraint(
            "refunded_cents >= 0 AND refunded_cents <= total_cents", name="refund_within_total"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    customer_id: Mapped[uuid.UUID]
    number: Mapped[str] = mapped_column(String(40))
    description: Mapped[str] = mapped_column(String(500))
    status: Mapped[OrderStatus] = mapped_column(str_enum(OrderStatus, "status"))
    total_cents: Mapped[int] = mapped_column(BigInteger)
    # Includes refunds whose outcome is still unknown.
    refunded_cents: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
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


def _status_in(statuses: frozenset[RunStatus]) -> TextClause:
    return text("status IN (" + ", ".join(f"'{status}'" for status in sorted(statuses)) + ")")


def active_run_condition() -> TextClause:
    """The predicate of the partial index that allows one active run per ticket."""
    return _status_in(ACTIVE_RUN_STATUSES)


class Run(Base, OrgScoped, CreatedAt):
    """One investigation of a ticket. The row is also its queue entry and its lock."""

    __tablename__ = "runs"
    __table_args__ = (
        ForeignKeyConstraint(["org_id", "ticket_id"], ["tickets.org_id", "tickets.id"]),
        ForeignKeyConstraint(["org_id", "created_by"], ["users.org_id", "users.id"]),
        UniqueConstraint("org_id", "id"),
        Index(None, "org_id", "created_at", "id"),
        Index(
            "uq_runs_active_ticket",
            "ticket_id",
            unique=True,
            postgresql_where=active_run_condition(),
        ),
        Index(
            "ix_runs_claimable",
            "available_at",
            postgresql_where=_status_in(frozenset({RunStatus.QUEUED, RunStatus.RUNNING})),
        ),
        CheckConstraint(
            "(status = 'running') = (lease_token IS NOT NULL) "
            "AND (lease_token IS NULL) = (lease_expires_at IS NULL)",
            name="lease_iff_running",
        ),
        CheckConstraint(
            "(status IN ('completed', 'failed')) = (finished_at IS NOT NULL)",
            name="finished_iff_terminal",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    ticket_id: Mapped[uuid.UUID]
    created_by: Mapped[uuid.UUID]
    provider: Mapped[str] = mapped_column(String(PROVIDER_NAME_LENGTH))
    status: Mapped[RunStatus] = mapped_column(
        str_enum(RunStatus, "status"), default=RunStatus.QUEUED
    )
    # Why the run failed, or None.
    stop_reason: Mapped[str | None] = mapped_column(String(60))
    summary: Mapped[str | None] = mapped_column(Text)

    max_steps: Mapped[int]
    max_tokens: Mapped[int]
    steps_used: Mapped[int] = mapped_column(default=0)
    input_tokens: Mapped[int] = mapped_column(default=0)
    output_tokens: Mapped[int] = mapped_column(default=0)
    # An estimate from list prices. None once any turn had an unknown price.
    cost_usd: Mapped[Decimal | None] = mapped_column(COST, default=Decimal(0))
    consecutive_invalid_calls: Mapped[int] = mapped_column(default=0)
    # Temporary failures since the last progress, and times a lease ran out.
    retries: Mapped[int] = mapped_column(default=0)
    recoveries: Mapped[int] = mapped_column(default=0)

    available_at: Mapped[datetime] = mapped_column(server_default=func.now())
    lease_token: Mapped[uuid.UUID | None]
    lease_expires_at: Mapped[datetime | None]
    last_event_seq: Mapped[int] = mapped_column(BigInteger, default=0)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]

    def move_to(self, status: RunStatus) -> None:
        self.status = check_transition(RUN_TRANSITIONS, self.status, status)
        if status is not RunStatus.RUNNING:
            self.lease_token = None
            self.lease_expires_at = None


class RunStep(Base, OrgScoped, CreatedAt):
    """One model turn, stored before anything it asks for is done."""

    __tablename__ = "run_steps"
    __table_args__ = (
        ForeignKeyConstraint(["org_id", "run_id"], ["runs.org_id", "runs.id"]),
        UniqueConstraint("org_id", "id"),
        UniqueConstraint("run_id", "position"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID]
    position: Mapped[int]
    text: Mapped[str] = mapped_column(Text)
    # Can differ from the run's, which names what was configured when it was queued.
    provider: Mapped[str] = mapped_column(String(PROVIDER_NAME_LENGTH))
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]
    cache_read_tokens: Mapped[int] = mapped_column(default=0)
    cache_write_tokens: Mapped[int] = mapped_column(default=0)
    cost_usd: Mapped[Decimal | None] = mapped_column(COST)
    # Kept for the provider only. JSON, because JSONB cannot hold every string and the
    # turn has to go back unchanged.
    provider_state: Mapped[JsonObject | None] = mapped_column(
        JSON(none_as_null=True), deferred=True
    )


class ToolCall(Base, OrgScoped, CreatedAt):
    __tablename__ = "tool_calls"
    __table_args__ = (
        ForeignKeyConstraint(["org_id", "run_id"], ["runs.org_id", "runs.id"]),
        ForeignKeyConstraint(["org_id", "step_id"], ["run_steps.org_id", "run_steps.id"]),
        UniqueConstraint("org_id", "id"),
        UniqueConstraint("run_id", "position"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID]
    step_id: Mapped[uuid.UUID]
    # Order within the run, across steps.
    position: Mapped[int]
    tool_name: Mapped[str] = mapped_column(String(100))
    # What the model proposed. Never changed; an approver's edit is stored on the approval.
    arguments: Mapped[Any] = mapped_column(JSONB)
    status: Mapped[CallStatus] = mapped_column(
        str_enum(CallStatus, "status"), default=CallStatus.PROPOSED
    )
    policy_outcome: Mapped[str | None] = mapped_column(String(40))
    policy_rule: Mapped[str | None] = mapped_column(String(80))
    result: Mapped[JsonObject | None]
    finished_at: Mapped[datetime | None]

    def move_to(self, status: CallStatus) -> None:
        self.status = check_transition(CALL_TRANSITIONS, self.status, status)


class Approval(Base, OrgScoped, CreatedAt):
    """A person's decision about one tool call."""

    __tablename__ = "approvals"
    __table_args__ = (
        ForeignKeyConstraint(["org_id", "run_id"], ["runs.org_id", "runs.id"]),
        ForeignKeyConstraint(["org_id", "tool_call_id"], ["tool_calls.org_id", "tool_calls.id"]),
        ForeignKeyConstraint(["org_id", "decided_by"], ["users.org_id", "users.id"]),
        UniqueConstraint("tool_call_id"),
        Index(None, "org_id", "created_at", "id"),
        CheckConstraint(
            "(status = 'pending') = (decided_by IS NULL) "
            "AND (decided_by IS NULL) = (decided_at IS NULL) "
            "AND (status = 'approved') = (final_arguments IS NOT NULL)",
            name="decision_complete",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID]
    tool_call_id: Mapped[uuid.UUID]
    status: Mapped[ApprovalStatus] = mapped_column(
        str_enum(ApprovalStatus, "status"), default=ApprovalStatus.PENDING
    )
    reason: Mapped[str] = mapped_column(String(300))
    # Exactly what may be executed. Set when approving, with the approver's edits applied.
    final_arguments: Mapped[JsonObject | None]
    edited: Mapped[bool] = mapped_column(default=False)
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[datetime | None]
    note: Mapped[str | None] = mapped_column(String(1_000))


class RunEvent(Base, OrgScoped, CreatedAt):
    """Append-only feed of a run. ``seq`` has no gaps and is the cursor for replay."""

    __tablename__ = "run_events"
    __table_args__ = (ForeignKeyConstraint(["org_id", "run_id"], ["runs.org_id", "runs.id"]),)

    run_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    type: Mapped[str] = mapped_column(String(60))
    data: Mapped[JsonObject]


class TicketReply(Base, OrgScoped, CreatedAt):
    """A reply written to the ticket. Delivering it to the customer is not implemented."""

    __tablename__ = "ticket_replies"
    __table_args__ = (
        ForeignKeyConstraint(["org_id", "ticket_id"], ["tickets.org_id", "tickets.id"]),
        ForeignKeyConstraint(["org_id", "run_id"], ["runs.org_id", "runs.id"]),
        ForeignKeyConstraint(["org_id", "tool_call_id"], ["tool_calls.org_id", "tool_calls.id"]),
        UniqueConstraint("tool_call_id"),
        Index(None, "org_id", "ticket_id", "created_at"),
        Index(None, "run_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    ticket_id: Mapped[uuid.UUID]
    run_id: Mapped[uuid.UUID]
    # One reply per tool call, whatever happens to the code that writes it.
    tool_call_id: Mapped[uuid.UUID]
    body: Mapped[str] = mapped_column(Text)


class Refund(Base, OrgScoped, CreatedAt):
    """Our record of a refund, committed before the payment provider is called."""

    __tablename__ = "refunds"
    __table_args__ = (
        ForeignKeyConstraint(["org_id", "order_id"], ["orders.org_id", "orders.id"]),
        ForeignKeyConstraint(["org_id", "customer_id"], ["customers.org_id", "customers.id"]),
        ForeignKeyConstraint(["org_id", "tool_call_id"], ["tool_calls.org_id", "tool_calls.id"]),
        UniqueConstraint("tool_call_id"),
        UniqueConstraint("idempotency_key"),
        Index(None, "org_id", "customer_id", "created_at"),
        CheckConstraint("amount_cents > 0", name="amount_positive"),
        CheckConstraint(
            "(status = 'succeeded') = (gateway_reference IS NOT NULL)",
            name="reference_iff_succeeded",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID]
    customer_id: Mapped[uuid.UUID]
    tool_call_id: Mapped[uuid.UUID]
    idempotency_key: Mapped[str] = mapped_column(String(100))
    amount_cents: Mapped[int] = mapped_column(BigInteger)
    reason: Mapped[str] = mapped_column(String(500))
    status: Mapped[RefundStatus] = mapped_column(
        str_enum(RefundStatus, "status"), default=RefundStatus.PENDING
    )
    gateway_reference: Mapped[str | None] = mapped_column(String(100))
    settled_at: Mapped[datetime | None]


class SandboxRefund(Base, OrgScoped, CreatedAt):
    """The sandbox payment provider's own ledger. Only ``payments.sandbox`` uses it."""

    __tablename__ = "sandbox_refunds"

    idempotency_key: Mapped[str] = mapped_column(String(100), primary_key=True)
    order_number: Mapped[str] = mapped_column(String(40))
    amount_cents: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))
    reference: Mapped[str] = mapped_column(String(100))
