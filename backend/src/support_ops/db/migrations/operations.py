"""Helpers for migrations.

Applied migrations depend on these, so change behaviour by adding a new function and
leave the existing ones alone.
"""

from alembic import op

APP_ROLE = "supportops_app"


def isolate_by_org(table: str, *, column: str = "org_id") -> None:
    """Limit every statement on ``table`` to the organisation of the transaction."""
    # current_setting() returns '' once a transaction-local value has been reset.
    condition = f"{column} = (SELECT NULLIF(current_setting('app.org_id', true), '')::uuid)"
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY org_isolation ON {table} USING ({condition}) WITH CHECK ({condition})"
    )


def allow_system_scope(table: str, command: str) -> None:
    """Let a system transaction run ``command`` on ``table`` for every organisation."""
    op.execute(
        f"CREATE POLICY system_{command.lower()} ON {table} FOR {command} "
        "USING ((SELECT current_setting('app.system_scope', true)) = 'on')"
    )


def grant(table: str, privileges: str) -> None:
    op.execute(f"GRANT {privileges} ON {table} TO {APP_ROLE}")


def make_append_only(table: str) -> None:
    op.execute(
        f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON {table} "
        "FOR EACH STATEMENT EXECUTE FUNCTION reject_modification()"
    )
