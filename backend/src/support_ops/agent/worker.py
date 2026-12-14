"""Taking runs from the queue and driving a bounded number of them at once.

The queue is the ``runs`` table. A worker claims a run by writing a lease token to it. If
the worker dies, the lease expires and any other worker claims the run again.
"""

import asyncio
import uuid
from datetime import timedelta

from sqlalchemy import and_, func, or_, select, text

from support_ops.agent.runtime import AgentRuntime, Lease
from support_ops.agent.states import RunStatus
from support_ops.config import Settings
from support_ops.db.models import Run
from support_ops.db.session import Database
from support_ops.logging import get_logger
from support_ops.services.events import record_event

logger = get_logger(__name__)


class Worker:
    def __init__(self, db: Database, runtime: AgentRuntime, settings: Settings) -> None:
        self._db = db
        self._runtime = runtime
        self._settings = settings
        self._stopping = False
        self._wake = asyncio.Event()

    def wake(self) -> None:
        """Look for work now instead of at the next poll."""
        self._wake.set()

    def stop(self) -> None:
        """Claim nothing more, and hand active runs back after their current step."""
        self._stopping = True
        self._wake.set()

    async def run(self) -> None:
        slots = asyncio.Semaphore(self._settings.worker_concurrency)
        async with asyncio.TaskGroup() as active:
            while not self._stopping:
                await slots.acquire()
                self._wake.clear()
                lease = None
                if not self._stopping:
                    try:
                        lease = await self.claim()
                    except Exception:
                        logger.exception("worker.claim_failed")
                if lease is not None:
                    active.create_task(self._drive(lease, slots))
                    continue
                slots.release()
                await self._idle()

    async def run_until_idle(self) -> None:
        """Process everything that can be claimed now. Used by tests and scripts."""
        while lease := await self.claim():
            await self._runtime.drive(lease)

    async def claim(self) -> Lease | None:
        """Lease the next run: one that is queued, or one whose worker disappeared."""
        async with self._db.system_session() as session:
            run = await session.scalar(
                select(Run)
                .where(
                    or_(
                        and_(Run.status == RunStatus.QUEUED, Run.available_at <= func.now()),
                        and_(Run.status == RunStatus.RUNNING, Run.lease_expires_at < func.now()),
                    )
                )
                .order_by(Run.available_at)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if run is None:
                return None
            # From here on the transaction belongs to the run's organisation.
            await session.execute(
                text("SELECT set_config('app.org_id', :org_id, true)"), {"org_id": str(run.org_id)}
            )
            lease = Lease(run_id=run.id, org_id=run.org_id, token=uuid.uuid4())
            if run.status is RunStatus.RUNNING:
                run.recoveries += 1
                event = "run.recovered"
            else:
                run.move_to(RunStatus.RUNNING)
                event = "run.resumed" if run.started_at else "run.started"
            if run.started_at is None:
                run.started_at = func.now()
            run.lease_token = lease.token
            run.lease_expires_at = func.now() + timedelta(seconds=self._settings.lease_seconds)
            record_event(session, run, event)
        return lease

    async def _drive(self, lease: Lease, slots: asyncio.Semaphore) -> None:
        try:
            await self._runtime.drive(lease, lambda: self._stopping)
        except Exception:
            # Treated like a crash: the lease runs out and the run is recovered, at most
            # ``max_recoveries`` times.
            logger.exception("run.crashed", run_id=str(lease.run_id))
        finally:
            slots.release()

    async def _idle(self) -> None:
        try:
            async with asyncio.timeout(self._settings.worker_poll_seconds):
                await self._wake.wait()
        except TimeoutError:
            pass
