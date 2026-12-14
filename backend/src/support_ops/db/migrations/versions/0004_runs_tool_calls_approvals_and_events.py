"""runs tool calls approvals and events

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from support_ops.db.migrations.operations import (
    allow_system_scope,
    grant,
    isolate_by_org,
    make_append_only,
)

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("ticket_id", sa.Uuid(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(length=80), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "queued",
                "running",
                "awaiting_approval",
                "completed",
                "failed",
                name="status",
                native_enum=False,
                create_constraint=True,
                length=40,
            ),
            nullable=False,
        ),
        sa.Column("stop_reason", sa.String(length=60), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("max_steps", sa.Integer(), nullable=False),
        sa.Column("max_tokens", sa.Integer(), nullable=False),
        sa.Column("steps_used", sa.Integer(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("consecutive_invalid_calls", sa.Integer(), nullable=False),
        sa.Column("retries", sa.Integer(), nullable=False),
        sa.Column("recoveries", sa.Integer(), nullable=False),
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("lease_token", sa.Uuid(), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_event_seq", sa.BigInteger(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(status = 'running') = (lease_token IS NOT NULL) AND (lease_token IS NULL) = (lease_expires_at IS NULL)",
            name=op.f("ck_runs_lease_iff_running"),
        ),
        sa.CheckConstraint(
            "(status IN ('completed', 'failed')) = (finished_at IS NOT NULL)",
            name=op.f("ck_runs_finished_iff_terminal"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "created_by"],
            ["users.org_id", "users.id"],
            name=op.f("fk_runs_org_id_created_by"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "ticket_id"],
            ["tickets.org_id", "tickets.id"],
            name=op.f("fk_runs_org_id_ticket_id"),
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_runs_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_runs")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_runs_org_id_id")),
    )
    op.create_index(
        "ix_runs_claimable",
        "runs",
        ["available_at"],
        unique=False,
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )
    op.create_index(
        op.f("ix_runs_org_id_created_at_id"), "runs", ["org_id", "created_at", "id"], unique=False
    )
    op.create_index(
        "uq_runs_active_ticket",
        "runs",
        ["ticket_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('awaiting_approval', 'queued', 'running')"),
    )
    op.create_table(
        "run_events",
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("seq", sa.BigInteger(), nullable=False),
        sa.Column("type", sa.String(length=60), nullable=False),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "run_id"],
            ["runs.org_id", "runs.id"],
            name=op.f("fk_run_events_org_id_run_id"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_run_events_org_id")
        ),
        sa.PrimaryKeyConstraint("run_id", "seq", name=op.f("pk_run_events")),
    )
    op.create_table(
        "run_steps",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "run_id"],
            ["runs.org_id", "runs.id"],
            name=op.f("fk_run_steps_org_id_run_id"),
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_run_steps_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_run_steps")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_run_steps_org_id_id")),
        sa.UniqueConstraint("run_id", "position", name=op.f("uq_run_steps_run_id_position")),
    )
    op.create_table(
        "tool_calls",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("step_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("tool_name", sa.String(length=100), nullable=False),
        sa.Column("arguments", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "proposed",
                "awaiting_approval",
                "approved",
                "executing",
                "succeeded",
                "failed",
                "invalid",
                "denied",
                "rejected",
                "skipped",
                "unresolved",
                name="status",
                native_enum=False,
                create_constraint=True,
                length=40,
            ),
            nullable=False,
        ),
        sa.Column("policy_outcome", sa.String(length=40), nullable=True),
        sa.Column("policy_rule", sa.String(length=80), nullable=True),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "run_id"],
            ["runs.org_id", "runs.id"],
            name=op.f("fk_tool_calls_org_id_run_id"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "step_id"],
            ["run_steps.org_id", "run_steps.id"],
            name=op.f("fk_tool_calls_org_id_step_id"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_tool_calls_org_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tool_calls")),
        sa.UniqueConstraint("org_id", "id", name=op.f("uq_tool_calls_org_id_id")),
        sa.UniqueConstraint("run_id", "position", name=op.f("uq_tool_calls_run_id_position")),
    )
    op.create_table(
        "approvals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("tool_call_id", sa.Uuid(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "approved",
                "rejected",
                name="status",
                native_enum=False,
                create_constraint=True,
                length=40,
            ),
            nullable=False,
        ),
        sa.Column("reason", sa.String(length=300), nullable=False),
        sa.Column(
            "final_arguments",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("edited", sa.Boolean(), nullable=False),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.String(length=1000), nullable=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(status = 'pending') = (decided_by IS NULL) AND (decided_by IS NULL) = (decided_at IS NULL) AND (status = 'approved') = (final_arguments IS NOT NULL)",
            name=op.f("ck_approvals_decision_complete"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "decided_by"],
            ["users.org_id", "users.id"],
            name=op.f("fk_approvals_org_id_decided_by"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "run_id"],
            ["runs.org_id", "runs.id"],
            name=op.f("fk_approvals_org_id_run_id"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "tool_call_id"],
            ["tool_calls.org_id", "tool_calls.id"],
            name=op.f("fk_approvals_org_id_tool_call_id"),
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_approvals_org_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approvals")),
        sa.UniqueConstraint("tool_call_id", name=op.f("uq_approvals_tool_call_id")),
    )
    op.create_index(
        op.f("ix_approvals_org_id_created_at_id"),
        "approvals",
        ["org_id", "created_at", "id"],
        unique=False,
    )
    op.create_table(
        "ticket_replies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("ticket_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("tool_call_id", sa.Uuid(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "run_id"],
            ["runs.org_id", "runs.id"],
            name=op.f("fk_ticket_replies_org_id_run_id"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "ticket_id"],
            ["tickets.org_id", "tickets.id"],
            name=op.f("fk_ticket_replies_org_id_ticket_id"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "tool_call_id"],
            ["tool_calls.org_id", "tool_calls.id"],
            name=op.f("fk_ticket_replies_org_id_tool_call_id"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_ticket_replies_org_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ticket_replies")),
        sa.UniqueConstraint("tool_call_id", name=op.f("uq_ticket_replies_tool_call_id")),
    )
    op.create_index(
        op.f("ix_ticket_replies_org_id_ticket_id_created_at"),
        "ticket_replies",
        ["org_id", "ticket_id", "created_at"],
        unique=False,
    )
    op.create_index(op.f("ix_ticket_replies_run_id"), "ticket_replies", ["run_id"], unique=False)

    for table in ("runs", "run_steps", "tool_calls", "approvals", "run_events", "ticket_replies"):
        isolate_by_org(table)
        grant(table, "SELECT, INSERT")
    for table in ("runs", "tool_calls", "approvals"):
        grant(table, "UPDATE")
    make_append_only("run_events")
    # The worker looks for work in every organisation.
    allow_system_scope("runs", "SELECT")
    allow_system_scope("runs", "UPDATE")


def downgrade() -> None:
    op.drop_index(op.f("ix_ticket_replies_run_id"), table_name="ticket_replies")
    op.drop_index(
        op.f("ix_ticket_replies_org_id_ticket_id_created_at"), table_name="ticket_replies"
    )
    op.drop_table("ticket_replies")
    op.drop_index(op.f("ix_approvals_org_id_created_at_id"), table_name="approvals")
    op.drop_table("approvals")
    op.drop_table("tool_calls")
    op.drop_table("run_steps")
    op.drop_table("run_events")
    op.drop_index(
        "uq_runs_active_ticket",
        table_name="runs",
        postgresql_where=sa.text("status IN ('awaiting_approval', 'queued', 'running')"),
    )
    op.drop_index(op.f("ix_runs_org_id_created_at_id"), table_name="runs")
    op.drop_index(
        "ix_runs_claimable",
        table_name="runs",
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )
    op.drop_table("runs")
