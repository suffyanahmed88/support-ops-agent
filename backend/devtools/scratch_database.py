"""Throwaway databases for the tests, the evaluation and the browser tests."""

import asyncio
import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import create_async_engine

BACKEND_DIR = Path(__file__).resolve().parent.parent
SCRATCH_SUFFIXES = ("_test", "_eval", "_e2e")


def recreate_and_migrate(owner_url: str) -> None:
    """Drop the database, create it again, and apply every migration."""
    asyncio.run(_recreate(owner_url))
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_DIR,
        env={**os.environ, "SUPPORTOPS_MIGRATION_DATABASE_URL": owner_url},
        check=True,
    )


async def _recreate(owner_url: str) -> None:
    url = make_url(owner_url)
    name = url.database
    if not name or not name.endswith(SCRATCH_SUFFIXES):
        raise RuntimeError(f"refusing to drop a database that is not a scratch one: {name!r}")
    engine = create_async_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    async with engine.connect() as connection:
        await connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        await connection.execute(text(f'CREATE DATABASE "{name}"'))
    await engine.dispose()
