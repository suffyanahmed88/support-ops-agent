"""Fixtures. Tests run against a real PostgreSQL server, never a substitute.

The test database is dropped, recreated and migrated with Alembic once per session.
The application connects with its restricted role, exactly as it does when deployed;
the owner role is used only for set-up and for inspecting state behind its back.
"""

import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from support_ops.db.base import Base
from support_ops.db.session import Database

BACKEND_DIR = Path(__file__).resolve().parent.parent

APP_URL = os.environ.get(
    "SUPPORTOPS_TEST_DATABASE_URL",
    "postgresql+asyncpg://supportops_app:supportops-app-dev@127.0.0.1:55433/supportops_test",
)
OWNER_URL = os.environ.get(
    "SUPPORTOPS_TEST_OWNER_DATABASE_URL",
    "postgresql+asyncpg://supportops:supportops-dev@127.0.0.1:55433/supportops_test",
)


async def _recreate_database() -> None:
    url = make_url(OWNER_URL)
    name = url.database
    if not name or not name.endswith("_test"):
        raise RuntimeError(f"refusing to drop a database that is not a test database: {name!r}")
    engine = create_async_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    async with engine.connect() as connection:
        await connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        await connection.execute(text(f'CREATE DATABASE "{name}"'))
    await engine.dispose()


@pytest.fixture(scope="session")
def migrated_database() -> None:
    asyncio.run(_recreate_database())
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_DIR,
        env={**os.environ, "SUPPORTOPS_MIGRATION_DATABASE_URL": OWNER_URL},
        check=True,
    )


@pytest.fixture(scope="session")
async def owner_engine(migrated_database: None) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(OWNER_URL, pool_size=1)
    yield engine
    await engine.dispose()


@pytest.fixture
async def owner(owner_engine: AsyncEngine) -> AsyncIterator[AsyncConnection]:
    """A connection that bypasses row-level security, for looking at the real state."""
    async with owner_engine.connect() as connection:
        await connection.execution_options(isolation_level="AUTOCOMMIT")
        yield connection


@pytest.fixture
async def db(owner_engine: AsyncEngine) -> AsyncIterator[Database]:
    """The application's database, empty."""
    tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
    async with owner_engine.begin() as connection:
        # Only a superuser can switch the append-only triggers off like this.
        await connection.execute(text("SET LOCAL session_replication_role = replica"))
        await connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    database = Database(APP_URL)
    yield database
    await database.dispose()
