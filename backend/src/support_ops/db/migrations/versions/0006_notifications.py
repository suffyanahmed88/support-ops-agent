"""notify listeners about run events and queued runs

Revision ID: 0006
Revises: 0005
"""

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Triggers, so that no code path can forget to notify. PostgreSQL delivers these when
    # the transaction commits and merges duplicates within it.
    op.execute(
        """
        CREATE FUNCTION notify_run_event() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            PERFORM pg_notify('run_events', NEW.run_id::text);
            RETURN NULL;
        END $$
        """
    )
    op.execute(
        "CREATE TRIGGER run_events_notify AFTER INSERT ON run_events "
        "FOR EACH ROW EXECUTE FUNCTION notify_run_event()"
    )
    op.execute(
        """
        CREATE FUNCTION notify_run_queued() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            PERFORM pg_notify('run_queue', '');
            RETURN NULL;
        END $$
        """
    )
    op.execute(
        "CREATE TRIGGER runs_notify AFTER INSERT OR UPDATE OF status ON runs "
        "FOR EACH ROW WHEN (NEW.status = 'queued') EXECUTE FUNCTION notify_run_queued()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER runs_notify ON runs")
    op.execute("DROP TRIGGER run_events_notify ON run_events")
    op.execute("DROP FUNCTION notify_run_queued()")
    op.execute("DROP FUNCTION notify_run_event()")
