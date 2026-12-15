"""Database sessions bound to one organisation.

There is deliberately no way to get a plain session. Every transaction declares whose
data it works on, and PostgreSQL row-level security filters each statement in it. A
transaction without an organisation sees no rows, so a mistake fails closed.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


class UnsafeDatabaseRoleError(RuntimeError):
    """The application is connected with a role that ignores row-level security."""


class Database:
    def __init__(
        self,
        url: str,
        *,
        pool_size: int = 5,
        max_overflow: int = 5,
        statement_timeout_seconds: float = 10.0,
    ) -> None:
        timeout_ms = str(int(statement_timeout_seconds * 1000))
        self.engine = create_async_engine(
            url,
            pool_size=pool_size,
            max_overflow=max_overflow,
            pool_pre_ping=True,
            # Statement parameters hold customer data, and database errors are logged.
            hide_parameters=True,
            # Also bounds how long a statement waits for a lock. Transactions never span an
            # external call, so one that sits idle is a bug and must not keep its locks.
            connect_args={
                "server_settings": {
                    "statement_timeout": timeout_ms,
                    "idle_in_transaction_session_timeout": timeout_ms,
                }
            },
        )
        self._sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    @asynccontextmanager
    async def org_session(
        self, org_id: uuid.UUID, *, snapshot: bool = False
    ) -> AsyncIterator[AsyncSession]:
        """One transaction that can only see and write rows of ``org_id``.

        By default each statement sees what is committed when it starts. With ``snapshot``
        the transaction is read-only and all its statements see the same moment. Use it to
        assemble one answer from several queries while a worker may be writing.
        """
        async with self._sessions() as session, session.begin():
            if snapshot:
                await session.execute(
                    text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                )
            await session.execute(
                text("SELECT set_config('app.org_id', :org_id, true)"), {"org_id": str(org_id)}
            )
            yield session

    @asynccontextmanager
    async def system_session(self) -> AsyncIterator[AsyncSession]:
        """One transaction with the narrow cross-organisation access the policies allow.

        Only three callers need it: login, which looks a user up by email, the worker,
        which picks the next run from the queue, and the metrics, which count active runs.
        """
        async with self._sessions() as session, session.begin():
            await session.execute(text("SELECT set_config('app.system_scope', 'on', true)"))
            yield session

    async def check_role(self) -> None:
        """Refuse to run as a role that bypasses row-level security."""
        async with self.engine.connect() as connection:
            unsafe = await connection.scalar(
                text("SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user")
            )
        if unsafe:
            raise UnsafeDatabaseRoleError(
                "SUPPORTOPS_DATABASE_URL uses a superuser or BYPASSRLS role, which would disable "
                "organisation isolation; use the restricted application role"
            )

    async def dispose(self) -> None:
        await self.engine.dispose()
