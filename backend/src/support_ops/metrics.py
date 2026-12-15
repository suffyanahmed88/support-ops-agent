"""Operational metrics in the Prometheus format.

They are served on a port of their own, which is closed unless ``SUPPORTOPS_METRICS_PORT`` is
set, so the public API never shows them. Labels only take values from short fixed lists: route
templates, status codes, stop reasons and the configured model. Organisations, customers and
identifiers never appear.

Counters belong to one process and start at zero with it. The process that runs the worker
counts runs and model calls; an API process counts requests.
"""

import asyncio
import math
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from decimal import Decimal

from prometheus_client import (
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    ProcessCollector,
    start_http_server,
)
from sqlalchemy import func, select

from support_ops.agent.states import ACTIVE_RUN_STATUSES, RunStatus
from support_ops.config import Settings
from support_ops.db.models import Run
from support_ops.db.session import Database
from support_ops.logging import get_logger

logger = get_logger(__name__)

SAMPLE_SECONDS = 15.0
_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})

registry = CollectorRegistry()
ProcessCollector(registry=registry)

_requests = Counter(
    "supportops_http_requests",
    "HTTP requests answered, by route template and status code.",
    ["method", "route", "status"],
    registry=registry,
)
_request_seconds = Histogram(
    "supportops_http_request_duration_seconds",
    "Time to answer an HTTP request.",
    ["route"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
    registry=registry,
)
_runs_finished = Counter(
    "supportops_runs_finished",
    "Runs that ended. The reason is empty for completed runs.",
    ["outcome", "reason"],
    registry=registry,
)
_active_runs = Gauge(
    "supportops_active_runs",
    "Runs that have not ended, of all organisations. Each one that is awaiting_approval is "
    "one action waiting for a person. NaN when the database could not be read.",
    ["status"],
    registry=registry,
)
_model_calls = Counter(
    "supportops_model_calls",
    "Model calls: ok, timeout, or the kind of error.",
    ["provider", "outcome"],
    registry=registry,
)
_model_tokens = Counter(
    "supportops_model_tokens",
    "Tokens reported by the provider.",
    ["provider", "direction"],
    registry=registry,
)
_model_cost = Counter(
    "supportops_model_cost_usd",
    "Estimated cost of the model calls with a known price.",
    ["provider"],
    registry=registry,
)
_model_unpriced = Counter(
    "supportops_model_calls_without_price",
    "Model calls that cost something unknown, which is missing from the cost above.",
    ["provider"],
    registry=registry,
)


def count_request(method: str, route: str | None, status: int | None, seconds: float) -> None:
    """``route`` is the template, never the path, which contains identifiers."""
    route = route or "unmatched"
    method = method if method in _METHODS else "other"
    _requests.labels(method, route, str(status or "none")).inc()
    _request_seconds.labels(route).observe(seconds)


def count_finished_run(status: RunStatus, reason: str | None) -> None:
    _runs_finished.labels(status.value, reason or "").inc()


def count_model_call(provider: str, outcome: str) -> None:
    _model_calls.labels(provider, outcome).inc()


def count_model_usage(
    provider: str, input_tokens: int, output_tokens: int, cost_usd: Decimal | None
) -> None:
    _model_tokens.labels(provider, "input").inc(input_tokens)
    _model_tokens.labels(provider, "output").inc(output_tokens)
    if cost_usd is None:
        _model_unpriced.labels(provider).inc()
    else:
        _model_cost.labels(provider).inc(float(cost_usd))


async def sample_active_runs(db: Database) -> None:
    try:
        async with db.system_session() as session:
            rows = await session.execute(
                select(Run.status, func.count().label("number"))
                .where(Run.status.in_(ACTIVE_RUN_STATUSES))
                .group_by(Run.status)
            )
            found = {row.status: row.number for row in rows}
        counts = {status: float(found.get(status, 0)) for status in ACTIVE_RUN_STATUSES}
    except Exception as error:
        # An old number would look like a healthy one.
        logger.warning("metrics.sample_failed", error=type(error).__name__)
        counts = dict.fromkeys(ACTIVE_RUN_STATUSES, math.nan)
    for status, count in counts.items():
        _active_runs.labels(status.value).set(count)


async def _keep_sampling(db: Database) -> None:
    while True:
        await sample_active_runs(db)
        await asyncio.sleep(SAMPLE_SECONDS)


@asynccontextmanager
async def serving_metrics(settings: Settings, db: Database) -> AsyncIterator[None]:
    """Serve the metrics while the process runs, if a port is configured."""
    if settings.metrics_port is None:
        yield
        return
    server, thread = start_http_server(settings.metrics_port, settings.metrics_host, registry)
    sampler = asyncio.create_task(_keep_sampling(db))
    logger.info("metrics.serving", host=settings.metrics_host, port=settings.metrics_port)
    try:
        yield
    finally:
        sampler.cancel()
        await asyncio.gather(sampler, return_exceptions=True)
        await asyncio.to_thread(server.shutdown)
        server.server_close()
        thread.join(timeout=1)
