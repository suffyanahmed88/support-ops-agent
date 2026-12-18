"""Guarantees that the database itself enforces."""

import uuid

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection

from support_ops.db.base import Base
from support_ops.db.models import ActorType, AuditEntry, Role, User
from support_ops.db.session import Database, UnsafeDatabaseRoleError

from .conftest import OWNER_URL
from .factories import create_org, create_user


async def test_every_table_has_forced_row_level_security(owner: AsyncConnection) -> None:
    rows = await owner.execute(
        text(
            "SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace "
            "AND relkind = 'r' AND relrowsecurity AND relforcerowsecurity"
        )
    )
    protected = {row.relname for row in rows}

    assert protected == {table.name for table in Base.metadata.sorted_tables}


async def test_a_query_without_a_filter_only_returns_the_callers_organisation(
    db: Database,
) -> None:
    org_a, org_b = await create_org(db, "org-a"), await create_org(db, "org-b")
    await create_user(db, org_a, Role.ADMIN)
    await create_user(db, org_b, Role.ADMIN)

    async with db.org_session(org_a.id) as session:
        users = (await session.scalars(select(User))).all()

    assert [user.org_id for user in users] == [org_a.id]


async def test_a_bulk_update_cannot_reach_another_organisation(db: Database) -> None:
    org_a, org_b = await create_org(db, "org-a"), await create_org(db, "org-b")
    victim = await create_user(db, org_b, Role.VIEWER)

    async with db.org_session(org_a.id) as session:
        await session.execute(update(User).values(is_active=False))

    async with db.org_session(org_b.id) as session:
        assert (await session.get_one(User, victim.id)).is_active


async def test_rows_cannot_be_written_into_another_organisation(db: Database) -> None:
    org_a, org_b = await create_org(db, "org-a"), await create_org(db, "org-b")

    with pytest.raises(DBAPIError, match="row-level security"):
        async with db.org_session(org_a.id) as session:
            session.add(
                User(
                    org_id=org_b.id,
                    email="intruder@org-b.example",
                    display_name="Intruder",
                    role=Role.ADMIN,
                    password_hash="unusable",
                )
            )


async def test_a_transaction_without_an_organisation_sees_nothing(db: Database) -> None:
    org_a = await create_org(db, "org-a")
    await create_user(db, org_a, Role.ADMIN)

    async with db.engine.connect() as connection:
        assert (await connection.execute(text("SELECT * FROM users"))).all() == []


async def test_the_organisation_does_not_leak_to_the_next_user_of_a_connection(
    db: Database,
) -> None:
    org_a = await create_org(db, "org-a")
    async with db.org_session(org_a.id):
        pass

    async with db.engine.connect() as connection:
        assert (await connection.execute(text("SELECT * FROM organizations"))).all() == []


@pytest.mark.parametrize(
    "statement", ["UPDATE audit_log SET action = 'x'", "DELETE FROM audit_log"]
)
async def test_the_audit_log_is_append_only(
    db: Database, owner: AsyncConnection, statement: str
) -> None:
    org_a = await create_org(db, "org-a")
    async with db.org_session(org_a.id) as session:
        session.add(
            AuditEntry(
                org_id=org_a.id,
                actor_type=ActorType.SYSTEM,
                action="test",
                entity_type="organization",
                entity_id=uuid.uuid4(),
                details={},
            )
        )

    with pytest.raises(DBAPIError, match="permission denied"):
        async with db.org_session(org_a.id) as session:
            await session.execute(text(statement))
    with pytest.raises(DBAPIError, match="append-only"):
        await owner.execute(text(statement))


async def test_a_role_that_bypasses_row_level_security_is_refused(
    db: Database, migrated_database: None
) -> None:
    await db.check_role()

    owner_database = Database(OWNER_URL)
    try:
        with pytest.raises(UnsafeDatabaseRoleError):
            await owner_database.check_role()
    finally:
        await owner_database.dispose()


async def test_a_snapshot_sees_one_moment_and_cannot_write(db: Database) -> None:
    org_a = await create_org(db, "org-a")

    async with db.org_session(org_a.id, snapshot=True) as session:
        before = (await session.scalars(select(User.id))).all()
        await create_user(db, org_a, Role.VIEWER)
        after = (await session.scalars(select(User.id))).all()
    with pytest.raises(DBAPIError, match="read-only transaction"):
        async with db.org_session(org_a.id, snapshot=True) as session:
            await session.execute(update(User).values(is_active=False))

    assert before == after == []
