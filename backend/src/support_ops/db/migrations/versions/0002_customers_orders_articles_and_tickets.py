"""customers orders articles and tickets

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from support_ops.db.migrations.operations import grant, isolate_by_org

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "customers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_customers_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_customers")),
        sa.UniqueConstraint("org_id", "email", name=op.f("uq_customers_org_id_email")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_customers_org_id_id")),
    )
    op.create_table(
        "policy_articles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("slug", sa.String(length=80), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "search_vector",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('english', title || ' ' || body)", persisted=True),
            nullable=False,
        ),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_policy_articles_org_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_policy_articles")),
        sa.UniqueConstraint("org_id", "slug", name=op.f("uq_policy_articles_org_id_slug")),
    )
    op.create_index(
        op.f("ix_policy_articles_search_vector"),
        "policy_articles",
        ["search_vector"],
        unique=False,
        postgresql_using="gin",
    )
    op.create_table(
        "orders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.String(length=40), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "processing",
                "shipped",
                "delivered",
                "cancelled",
                name="status",
                native_enum=False,
                create_constraint=True,
                length=40,
            ),
            nullable=False,
        ),
        sa.Column("total_cents", sa.BigInteger(), nullable=False),
        sa.Column("placed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.CheckConstraint("total_cents >= 0", name=op.f("ck_orders_total_not_negative")),
        sa.ForeignKeyConstraint(
            ["org_id", "customer_id"],
            ["customers.org_id", "customers.id"],
            name=op.f("fk_orders_org_id_customer_id"),
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_orders_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_orders")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_orders_org_id_id")),
        sa.UniqueConstraint("org_id", "number", name=op.f("uq_orders_org_id_number")),
    )
    op.create_index(
        op.f("ix_orders_org_id_customer_id_placed_at"),
        "orders",
        ["org_id", "customer_id", "placed_at"],
        unique=False,
    )
    op.create_table(
        "tickets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=100), nullable=True),
        sa.Column("subject", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "open",
                "in_progress",
                "answered",
                "needs_human",
                name="status",
                native_enum=False,
                create_constraint=True,
                length=40,
            ),
            nullable=False,
        ),
        sa.Column("assigned_team", sa.String(length=40), nullable=True),
        sa.Column("escalation_summary", sa.Text(), nullable=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "created_by"],
            ["users.org_id", "users.id"],
            name=op.f("fk_tickets_org_id_created_by"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "customer_id"],
            ["customers.org_id", "customers.id"],
            name=op.f("fk_tickets_org_id_customer_id"),
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_tickets_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tickets")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_tickets_org_id_id")),
        sa.UniqueConstraint(
            "org_id", "idempotency_key", name=op.f("uq_tickets_org_id_idempotency_key")
        ),
    )
    op.create_index(
        op.f("ix_tickets_org_id_created_at_id"),
        "tickets",
        ["org_id", "created_at", "id"],
        unique=False,
    )

    for table in ("customers", "orders", "policy_articles", "tickets"):
        isolate_by_org(table)
        grant(table, "SELECT, INSERT")
    grant("tickets", "UPDATE")
    # SELECT ... FOR UPDATE needs UPDATE on some column. The application locks these rows
    # but cannot change a name, an amount or an owner.
    grant("customers", "UPDATE (id)")
    grant("orders", "UPDATE (id)")


def downgrade() -> None:
    op.drop_index(op.f("ix_tickets_org_id_created_at_id"), table_name="tickets")
    op.drop_table("tickets")
    op.drop_index(op.f("ix_orders_org_id_customer_id_placed_at"), table_name="orders")
    op.drop_table("orders")
    op.drop_index(
        op.f("ix_policy_articles_search_vector"),
        table_name="policy_articles",
        postgresql_using="gin",
    )
    op.drop_table("policy_articles")
    op.drop_table("customers")
