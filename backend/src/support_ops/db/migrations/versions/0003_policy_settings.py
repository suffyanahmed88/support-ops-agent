"""policy settings

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from support_ops.db.migrations.operations import grant, isolate_by_org

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "policy_settings",
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("auto_refund_limit_cents", sa.BigInteger(), nullable=False),
        sa.Column("max_refund_cents", sa.BigInteger(), nullable=False),
        sa.Column("refund_window_days", sa.Integer(), nullable=False),
        sa.Column("max_order_age_days", sa.Integer(), nullable=False),
        sa.Column("auto_reply", sa.Boolean(), nullable=False),
        sa.Column("max_auto_replies_per_run", sa.Integer(), nullable=False),
        sa.Column("allowed_link_domains", postgresql.ARRAY(sa.String(length=253)), nullable=False),
        sa.CheckConstraint(
            "auto_refund_limit_cents >= 0 AND auto_refund_limit_cents <= max_refund_cents",
            name=op.f("ck_policy_settings_limits_ordered"),
        ),
        sa.CheckConstraint(
            "refund_window_days >= 1 AND max_order_age_days >= 0 AND max_auto_replies_per_run >= 0",
            name=op.f("ck_policy_settings_values_in_range"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_policy_settings_org_id")
        ),
        sa.PrimaryKeyConstraint("org_id", name=op.f("pk_policy_settings")),
    )

    isolate_by_org("policy_settings")
    grant("policy_settings", "SELECT, INSERT, UPDATE")


def downgrade() -> None:
    op.drop_table("policy_settings")
