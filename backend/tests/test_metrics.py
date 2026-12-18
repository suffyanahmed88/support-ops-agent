import math
import socket
import uuid
from decimal import Decimal

import httpx
import pytest

from support_ops.config import Settings
from support_ops.db.models import Role
from support_ops.db.session import Database
from support_ops.llm.base import ModelRequest, ModelResponse, ModelUnavailableError
from support_ops.llm.scripted import call, say
from support_ops.main import create_app
from support_ops.metrics import registry, sample_active_runs

from .factories import Tenant
from .harness import Harness

LOOK_UP = call(("get_customer", {}))


def value(name: str, **labels: str) -> float:
    return registry.get_sample_value(f"supportops_{name}", labels) or 0


async def test_requests_are_counted_by_route_and_never_by_path(
    client: httpx.AsyncClient, org_a: Tenant
) -> None:
    labels = {"method": "GET", "route": "/v1/runs/{run_id}", "status": "404"}
    before = value("http_requests_total", **labels)
    missing = uuid.uuid4()
    await client.get(f"/v1/runs/{missing}", headers=org_a.headers(Role.VIEWER))
    await client.get(f"/{missing}")
    await client.request("BREW", "/healthz")

    assert value("http_requests_total", **labels) == before + 1
    assert value("http_requests_total", method="GET", route="unmatched", status="404") >= 1
    labelled = {
        label
        for metric in registry.collect()
        for sample in metric.samples
        for label in sample.labels.values()
    }
    assert "BREW" not in labelled
    assert not [label for label in labelled if str(missing) in label]


async def test_runs_and_model_calls_are_counted(harness: Harness) -> None:
    attempts = 0

    def sometimes_down(_: ModelRequest) -> ModelResponse:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise ModelUnavailableError("busy")
        return ModelResponse(text="Done.", usage=say("").usage, cost_usd=None)

    def counted() -> list[float]:
        return [
            value("runs_finished_total", outcome="completed", reason=""),
            value("runs_finished_total", outcome="failed", reason="step_budget_exhausted"),
            value("model_calls_total", provider="scripted", outcome="ok"),
            value("model_calls_total", provider="scripted", outcome="model_unavailable"),
            value("model_tokens_total", provider="scripted", direction="input"),
            value("model_cost_usd_total", provider="scripted"),
            value("model_calls_without_price_total", provider="scripted"),
        ]

    before = counted()
    priced = ModelResponse(
        text="", usage=say("").usage, tool_calls=LOOK_UP.tool_calls, cost_usd=Decimal("0.25")
    )
    await harness.play([priced, sometimes_down])
    await harness.play([LOOK_UP], run_max_steps=1)

    changes = [after - start for after, start in zip(counted(), before, strict=True)]
    assert changes == [1, 1, 3, 1, 1_200, 0.25, 1]


async def test_waiting_approvals_of_all_organisations_are_counted(
    db: Database, org_a: Tenant, org_b: Tenant, settings: Settings
) -> None:
    held = call(("send_reply", {"body": "See https://elsewhere.example"}))
    for tenant in (org_a, org_b):
        await Harness(db, tenant, settings).play([held])
    await Harness(db, org_a, settings).start()

    await sample_active_runs(db)

    assert value("active_runs", status="awaiting_approval") == 2
    assert value("active_runs", status="queued") == 1
    assert value("active_runs", status="running") == 0


@pytest.fixture
def open_port() -> int:
    with socket.create_server(("127.0.0.1", 0)) as listener:
        port: int = listener.getsockname()[1]
    return port


async def test_metrics_have_their_own_port(
    db: Database, settings: Settings, open_port: int
) -> None:
    app = create_app(settings.model_copy(update={"metrics_port": open_port}))
    address = f"http://127.0.0.1:{open_port}/metrics"
    async with httpx.AsyncClient() as outside:
        async with app.router.lifespan_context(app):
            served = await outside.get(address)
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as public:
                assert (await public.get("/metrics")).status_code == 404
        with pytest.raises(httpx.ConnectError):
            await outside.get(address)
    assert "supportops_active_runs" in served.text


def test_metrics_are_off_by_default(settings: Settings) -> None:
    assert (
        Settings(_env_file=None, environment="development", database_url="x").metrics_port is None
    )


async def test_an_unreadable_database_does_not_show_an_old_number() -> None:
    unreachable = Database("postgresql+asyncpg://nobody:nothing@127.0.0.1:1/none")
    await sample_active_runs(unreachable)
    assert math.isnan(value("active_runs", status="queued"))
    await unreachable.dispose()
