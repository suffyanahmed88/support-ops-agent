"""Application factory and the worker process."""

import asyncio
import signal
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from support_ops.agent.runtime import AgentRuntime
from support_ops.agent.tools import default_tools
from support_ops.agent.worker import Worker
from support_ops.api import (
    approvals,
    audit,
    auth,
    environment,
    health,
    policy,
    runs,
    stream,
    tickets,
)
from support_ops.api.deps import AppState
from support_ops.api.middleware import RequestContextMiddleware
from support_ops.api.problems import install_error_handlers
from support_ops.auth.tokens import TokenService
from support_ops.config import Settings, get_settings
from support_ops.db.session import Database
from support_ops.llm.base import ModelProvider
from support_ops.llm.factory import build_provider, provider_name
from support_ops.logging import configure_logging
from support_ops.metrics import serving_metrics
from support_ops.payments.gateway import PaymentGateway
from support_ops.payments.sandbox import SandboxGateway
from support_ops.rate_limit import RateLimiter
from support_ops.services.notifications import Notifier


@asynccontextmanager
async def open_database(settings: Settings) -> AsyncIterator[Database]:
    db = Database(
        settings.database_url,
        pool_size=settings.database_pool_size,
        max_overflow=settings.database_max_overflow,
        statement_timeout_seconds=settings.database_statement_timeout_seconds,
    )
    try:
        await db.check_role()
        yield db
    finally:
        await db.dispose()


@asynccontextmanager
async def running_worker(worker: Worker, grace_seconds: float) -> AsyncIterator[None]:
    """Run a worker. On exit, let active runs reach a safe point, then cancel the rest.

    A cancelled run keeps its lease and is recovered by another worker when that expires.
    """
    task = asyncio.create_task(worker.run())
    try:
        yield
    finally:
        worker.stop()
        await asyncio.wait([task], timeout=grace_seconds)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@asynccontextmanager
async def open_provider(settings: Settings) -> AsyncIterator[ModelProvider]:
    provider = build_provider(settings)
    try:
        yield provider
    finally:
        await provider.close()


def build_worker(
    db: Database, settings: Settings, provider: ModelProvider, gateway: PaymentGateway
) -> Worker:
    return Worker(db, AgentRuntime(db, provider, gateway, default_tools(), settings), settings)


def create_app(
    settings: Settings | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        notifier = Notifier(settings.database_url)
        async with (
            open_database(settings) as db,
            notifier.listening(),
            serving_metrics(settings, db),
        ):
            app.state.support_ops = AppState(
                settings=settings,
                db=db,
                tokens=TokenService(settings),
                login_by_address=RateLimiter(settings.login_attempts_per_address),
                login_by_account=RateLimiter(settings.login_attempts_per_account),
                ticket_intake=RateLimiter(settings.tickets_per_minute),
                run_starts=RateLimiter(settings.runs_per_minute),
                provider_name=provider_name(settings),
                tools=default_tools(),
                notifier=notifier,
                streams=asyncio.Semaphore(settings.max_streams),
            )
            if not settings.embedded_worker:
                yield
                return
            async with open_provider(settings) as provider:
                worker = build_worker(db, settings, provider, SandboxGateway(db))
                notifier.on_queued(worker.wake)
                async with running_worker(worker, settings.shutdown_grace_seconds):
                    yield

    development = settings.environment == "development"
    app = FastAPI(
        title="support-ops-agent",
        version="0.1.0",
        lifespan=lifespan,
        openapi_url="/openapi.json" if development else None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Request-ID"],
        expose_headers=["X-Request-ID", "Retry-After"],
    )
    # Added last so that it is outermost and also covers CORS responses. The headers
    # are off in development because they would block the interactive API docs.
    app.add_middleware(
        RequestContextMiddleware,
        max_body_bytes=settings.max_body_bytes,
        security_headers=not development,
    )
    install_error_handlers(app)
    for module in (health, auth, environment, tickets, runs, stream, approvals, policy, audit):
        app.include_router(module.router)
    return app


async def run_worker(settings: Settings) -> None:
    """The body of ``python -m support_ops worker``."""
    configure_logging(settings.log_level)
    stopped = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signal_number in (signal.SIGINT, signal.SIGTERM):
        # signal.signal also works on Windows, where loop.add_signal_handler does not.
        signal.signal(signal_number, lambda *_: loop.call_soon_threadsafe(stopped.set))
    notifier = Notifier(settings.database_url)
    async with (
        open_provider(settings) as provider,
        open_database(settings) as db,
        notifier.listening(),
        serving_metrics(settings, db),
    ):
        worker = build_worker(db, settings, provider, SandboxGateway(db))
        notifier.on_queued(worker.wake)
        async with running_worker(worker, settings.shutdown_grace_seconds):
            await stopped.wait()
