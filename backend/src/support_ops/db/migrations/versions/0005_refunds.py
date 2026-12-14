"""refunds

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op

from support_ops.db.migrations.operations import grant, isolate_by_org

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sandbox_refunds",
        sa.Column("idempotency_key", sa.String(length=100), nullable=False),
        sa.Column("order_number", sa.String(length=40), nullable=False),
        sa.Column("amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("reference", sa.String(length=100), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_sandbox_refunds_org_id")
        ),
        sa.PrimaryKeyConstraint("idempotency_key", name=op.f("pk_sandbox_refunds")),
    )
    op.create_table(
        "refunds",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("tool_call_id", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=100), nullable=False),
        sa.Column("amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "succeeded",
                "failed",
                "unresolved",
                name="status",
                native_enum=False,
                create_constraint=True,
                length=40,
            ),
            nullable=False,
        ),
        sa.Column("gateway_reference", sa.String(length=100), nullable=True),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(status = 'succeeded') = (gateway_reference IS NOT NULL)",
            name=op.f("ck_refunds_reference_iff_succeeded"),
        ),
        sa.CheckConstraint("amount_cents > 0", name=op.f("ck_refunds_amount_positive")),
        sa.ForeignKeyConstraint(
            ["org_id", "customer_id"],
            ["customers.org_id", "customers.id"],
            name=op.f("fk_refunds_org_id_customer_id"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "order_id"],
            ["orders.org_id", "orders.id"],
            name=op.f("fk_refunds_org_id_order_id"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "tool_call_id"],
            ["tool_calls.org_id", "tool_calls.id"],
            name=op.f("fk_refunds_org_id_tool_call_id"),
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_refunds_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_refunds")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_refunds_idempotency_key")),
        sa.UniqueConstraint("tool_call_id", name=op.f("uq_refunds_tool_call_id")),
    )
    op.create_index(
        op.f("ix_refunds_org_id_customer_id_created_at"),
        "refunds",
        ["org_id", "customer_id", "created_at"],
        unique=False,
    )
    op.add_column(
        "orders", sa.Column("refunded_cents", sa.BigInteger(), server_default="0", nullable=False)
    )

    op.create_check_constraint(
        "refund_within_total",
        "orders",
        "refunded_cents >= 0 AND refunded_cents <= total_cents",
    )
    grant("orders", "UPDATE (refunded_cents)")
    for table in ("refunds", "sandbox_refunds"):
        isolate_by_org(table)
        grant(table, "SELECT, INSERT")
    grant("refunds", "UPDATE")


def downgrade() -> None:
    op.drop_column("orders", "refunded_cents")
    op.drop_index(op.f("ix_refunds_org_id_customer_id_created_at"), table_name="refunds")
    op.drop_table("refunds")
    op.drop_table("sandbox_refunds")
