"""Waking up streams and workers with PostgreSQL LISTEN/NOTIFY.

A notification only says "look again". The data is always read from the tables, so a lost
notification costs time, up to the next poll, and never an event or a run.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from typing import Any

import asyncpg
from sqlalchemy import make_url

from support_ops.logging import get_logger

logger = get_logger(__name__)

RECONNECT_SECONDS = 2.0


class Notifier:
    """One listening connection per process, shared by all streams and the worker."""

    def __init__(self, database_url: str) -> None:
        url = make_url(database_url).set(drivername="postgresql")
        self._dsn = url.render_as_string(hide_password=False)
        self._subscribers: dict[uuid.UUID, set[asyncio.Event]] = {}
        self._on_queued: Callable[[], None] = lambda: None

    def on_queued(self, callback: Callable[[], None]) -> None:
        self._on_queued = callback

    @contextmanager
    def subscribe(self, run_id: uuid.UUID) -> Iterator[asyncio.Event]:
        """An event that is set whenever the run may have something new."""
        changed = asyncio.Event()
        self._subscribers.setdefault(run_id, set()).add(changed)
        try:
            yield changed
        finally:
            remaining = self._subscribers[run_id]
            remaining.discard(changed)
            if not remaining:
                del self._subscribers[run_id]

    @asynccontextmanager
    async def listening(self) -> AsyncIterator[None]:
        task = asyncio.create_task(self._listen())
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _listen(self) -> None:
        while True:
            try:
                await self._listen_until_disconnected()
            except (OSError, asyncpg.PostgresError, asyncpg.InterfaceError) as error:
                logger.warning("notifications.disconnected", error=type(error).__name__)
            await asyncio.sleep(RECONNECT_SECONDS)

    async def _listen_until_disconnected(self) -> None:
        connection = await asyncpg.connect(self._dsn, timeout=10)
        closed = asyncio.Event()
        try:
            connection.add_termination_listener(lambda _: closed.set())
            await connection.add_listener("run_events", self._event_added)
            await connection.add_listener("run_queue", lambda *_: self._on_queued())
            # Anything that happened while nobody was listening.
            for run_id in list(self._subscribers):
                self._wake(run_id)
            self._on_queued()
            await closed.wait()
        finally:
            await connection.close(timeout=2)

    def _event_added(self, _connection: Any, _pid: int, _channel: str, payload: object) -> None:
        self._wake(uuid.UUID(str(payload)))

    def _wake(self, run_id: uuid.UUID) -> None:
        for changed in self._subscribers.get(run_id, ()):
            changed.set()
