"""Liveness and readiness. Neither needs authentication nor reveals details."""

import asyncio
from functools import lru_cache
from pathlib import Path

from alembic.script import ScriptDirectory
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from support_ops import db as db_package
from support_ops.api.deps import StateDep
from support_ops.logging import get_logger

logger = get_logger(__name__)
router = APIRouter(tags=["health"])

READINESS_TIMEOUT_SECONDS = 3.0


@lru_cache
def expected_revision() -> str | None:
    migrations = Path(db_package.__file__).parent / "migrations"
    return ScriptDirectory(str(migrations)).get_current_head()


@router.get("/healthz")
async def liveness() -> dict[str, str]:
    """The process is up. It does not check dependencies, so an outage does not restart it."""
    return {"status": "ok"}


@router.get("/readyz")
async def readiness(state: StateDep) -> JSONResponse:
    """The database answers and has the schema this version was built for."""
    reason = None
    try:
        async with (
            asyncio.timeout(READINESS_TIMEOUT_SECONDS),
            state.db.engine.connect() as connection,
        ):
            revision = await connection.scalar(text("SELECT version_num FROM alembic_version"))
        if revision != expected_revision():
            reason = "schema_out_of_date"
    except Exception as error:
        logger.warning("readiness.failed", error=repr(error))
        reason = "database_unavailable"
    if reason:
        return JSONResponse({"status": "unavailable", "reason": reason}, status_code=503)
    return JSONResponse({"status": "ready"})
