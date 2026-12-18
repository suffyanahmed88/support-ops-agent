"""Fixtures. Tests run against a real PostgreSQL server, never a substitute.

The test database is dropped, recreated and migrated with Alembic once per session.
The application connects with its restricted role, exactly as it does when deployed;
the owner role is used only for set-up and for inspecting state behind its back.
"""

import os
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from devtools.scratch_database import recreate_and_migrate
from support_ops.config import Settings
from support_ops.db.models import Organization
from support_ops.db.session import Database
from support_ops.main import create_app

from .factories import Tenant, create_tenant
from .harness import Harness

APP_URL = os.environ.get(
    "SUPPORTOPS_TEST_DATABASE_URL",
    "postgresql+asyncpg://supportops_app:supportops-app-dev@127.0.0.1:55433/supportops_test",
)
OWNER_URL = os.environ.get(
    "SUPPORTOPS_TEST_OWNER_DATABASE_URL",
    "postgresql+asyncpg://supportops:supportops-dev@127.0.0.1:55433/supportops_test",
)


@pytest.fixture(scope="session")
def migrated_database() -> None:
    recreate_and_migrate(OWNER_URL)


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
    tables = ", ".join(table.name for table in Organization.metadata.sorted_tables)
    async with owner_engine.begin() as connection:
        # Only a superuser can switch the append-only triggers off like this.
        await connection.execute(text("SET LOCAL session_replication_role = replica"))
        await connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    database = Database(APP_URL)
    yield database
    await database.dispose()


@pytest.fixture(scope="session")
def settings() -> Settings:
    return Settings(
        _env_file=None,
        environment="test",
        log_level="WARNING",
        database_url=APP_URL,
        secret_key=SecretStr("test-secret-" + "x" * 32),
        tickets_per_minute=10,
        retry_base_seconds=0,
        stream_auth_timeout_seconds=3,
        stream_poll_seconds=60,
        max_streams=2,
        cors_origins=["https://console.example"],
        embedded_worker=False,
    )


@pytest.fixture
async def app(db: Database, settings: Settings) -> AsyncIterator[FastAPI]:
    application = create_app(settings)
    async with application.router.lifespan_context(application):
        yield application


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


@pytest.fixture
async def org_a(db: Database, settings: Settings) -> Tenant:
    return await create_tenant(db, settings, "org-a")


@pytest.fixture
async def org_b(db: Database, settings: Settings) -> Tenant:
    return await create_tenant(db, settings, "org-b")


@pytest.fixture
def harness(db: Database, org_a: Tenant, settings: Settings) -> Harness:
    return Harness(db, org_a, settings)
