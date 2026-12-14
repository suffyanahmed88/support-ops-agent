"""Alembic environment. Migrations connect as the owner role, not the application role."""

import asyncio

from alembic import context
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from support_ops.db import models
from support_ops.db.base import Base

assert models  # noqa: S101 (imported so that every table is registered on the metadata)


class MigrationSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SUPPORTOPS_", env_file=".env", extra="ignore")

    migration_database_url: str


def run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


async def main() -> None:
    engine = create_async_engine(MigrationSettings().migration_database_url)
    async with engine.connect() as connection:
        await connection.run_sync(run_migrations)
    await engine.dispose()


if context.is_offline_mode():
    raise SystemExit("offline migrations are not supported")
asyncio.run(main())
