"""login sessions

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op

from support_ops.db.migrations.operations import grant, isolate_by_org

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "operator_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "user_id"],
            ["users.org_id", "users.id"],
            name=op.f("fk_operator_sessions_org_id_user_id"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_operator_sessions_org_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_operator_sessions")),
    )
    op.create_index(
        op.f("ix_operator_sessions_user_id"), "operator_sessions", ["user_id"], unique=False
    )

    isolate_by_org("operator_sessions")
    # Only the end of a session ever changes.
    grant("operator_sessions", "SELECT, INSERT, DELETE, UPDATE (ended_at)")


def downgrade() -> None:
    op.drop_index(op.f("ix_operator_sessions_user_id"), table_name="operator_sessions")
    op.drop_table("operator_sessions")
