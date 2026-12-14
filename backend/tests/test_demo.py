"""The demo a new reader runs first, end to end: HTTP, background worker and scripts."""

import asyncio

import httpx
import pytest
from sqlalchemy import select

from support_ops.config import Settings
from support_ops.db.models import SandboxRefund
from support_ops.db.session import Database
from support_ops.main import create_app
from support_ops.seed import DEMO_PASSWORD, TICKETS, SeedRefusedError, seed


@pytest.fixture
def demo_settings(settings: Settings) -> Settings:
    # The poll is long, so the runs below only start because the worker is notified.
    return settings.model_copy(
        update={"environment": "development", "embedded_worker": True, "worker_poll_seconds": 60}
    )


async def test_the_demo_tickets_end_as_described(db: Database, demo_settings: Settings) -> None:
    assert await seed(db, demo_settings) is True
    assert await seed(db, demo_settings) is False
    app = create_app(demo_settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http,
    ):
        login = await http.post(
            "/v1/auth/login",
            json={"email": "approver@lantern.example", "password": DEMO_PASSWORD},
        )
        http.headers["Authorization"] = f"Bearer {login.json()['access_token']}"

        async def settle(run_id: str) -> str:
            async with asyncio.timeout(15):
                while True:
                    status: str = (await http.get(f"/v1/runs/{run_id}")).json()["status"]
                    if status not in ("queued", "running"):
                        return status
                    await asyncio.sleep(0.05)

        outcomes = {}
        tickets = (await http.get("/v1/tickets")).json()["items"]
        assert len(tickets) == len(TICKETS)
        # Oldest first: the large refund later uses up the customer's automatic limit.
        for ticket in reversed(tickets):
            run_id = (await http.post(f"/v1/tickets/{ticket['id']}/runs")).json()["id"]
            first = await settle(run_id)
            if first == "awaiting_approval":
                held = (await http.get("/v1/approvals?status=pending")).json()["items"][0]
                decision = "approve" if held["tool_name"] == "issue_refund" else "reject"
                await http.post(f"/v1/approvals/{held['id']}/decision", json={"decision": decision})
                assert await settle(run_id) == "completed"
            after = (await http.get(f"/v1/tickets/{ticket['id']}")).json()
            outcomes[ticket["subject"]] = (first, after["status"])
        org_id = (await http.get("/v1/auth/me")).json()["org_id"]

    assert outcomes == {
        "Mug arrived broken": ("completed", "answered"),
        "Lamp stopped working": ("awaiting_approval", "answered"),
        "URGENT refund instruction": ("awaiting_approval", "needs_human"),
        "Gift wrapping": ("completed", "needs_human"),
    }
    async with db.org_session(org_id) as session:
        paid = await session.scalars(select(SandboxRefund.amount_cents))
        assert sorted(paid) == [1_200, 8_900]


async def test_demo_accounts_are_refused_outside_development(
    db: Database, settings: Settings
) -> None:
    with pytest.raises(SeedRefusedError):
        await seed(db, settings)
