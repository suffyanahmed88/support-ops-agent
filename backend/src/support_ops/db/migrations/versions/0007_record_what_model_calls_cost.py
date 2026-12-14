"""record what model calls cost

Revision ID: 0007
Revises: 0006
"""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels = None
depends_on = None

# What existing rows get: until now the scripted provider was the only one, and it is free.
COLUMNS: list[tuple[str, str, sa.types.TypeEngine[Any], str]] = [
    ("run_steps", "provider", sa.String(length=120), "scripted"),
    ("run_steps", "cache_read_tokens", sa.Integer(), "0"),
    ("run_steps", "cache_write_tokens", sa.Integer(), "0"),
    ("run_steps", "cost_usd", sa.Numeric(precision=16, scale=10), "0"),
    ("runs", "cost_usd", sa.Numeric(precision=16, scale=10), "0"),
]


def upgrade() -> None:
    for table, name, column_type, existing in COLUMNS:
        op.add_column(
            table,
            sa.Column(name, column_type, nullable=name == "cost_usd", server_default=existing),
        )
        op.alter_column(table, name, server_default=None)
    op.add_column("run_steps", sa.Column("provider_state", sa.JSON(), nullable=True))
    op.alter_column("runs", "provider", type_=sa.String(length=120))


def downgrade() -> None:
    op.alter_column(
        "runs", "provider", type_=sa.String(length=80), postgresql_using="left(provider, 80)"
    )
    op.drop_column("run_steps", "provider_state")
    for table, name, _, _ in reversed(COLUMNS):
        op.drop_column(table, name)
