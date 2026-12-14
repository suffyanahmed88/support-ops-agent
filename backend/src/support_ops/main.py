"""Application factory."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from support_ops.api import auth, health, policy, tickets
from support_ops.api.deps import AppState
from support_ops.api.middleware import RequestContextMiddleware
from support_ops.api.problems import install_error_handlers
from support_ops.auth.tokens import TokenService
from support_ops.config import Settings, get_settings
from support_ops.db.session import Database
from support_ops.logging import configure_logging
from support_ops.rate_limit import RateLimiter


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        db = Database(
            settings.database_url,
            pool_size=settings.database_pool_size,
            max_overflow=settings.database_max_overflow,
        )
        try:
            await db.check_role()
            app.state.support_ops = AppState(
                settings=settings,
                db=db,
                tokens=TokenService(settings),
                login_by_address=RateLimiter(settings.login_attempts_per_address),
                login_by_account=RateLimiter(settings.login_attempts_per_account),
                ticket_intake=RateLimiter(settings.tickets_per_minute),
            )
            yield
        finally:
            await db.dispose()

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
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(tickets.router)
    app.include_router(policy.router)
    return app
