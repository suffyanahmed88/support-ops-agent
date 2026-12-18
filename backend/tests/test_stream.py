"""The event stream, over a real server and real WebSocket connections."""

import asyncio
import json
import socket
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Any, cast

import httpx
import pytest
import uvicorn
from fastapi import FastAPI, WebSocket
from sqlalchemy import Update, func, update
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.typing import Origin

from support_ops.api.deps import AppState
from support_ops.api.stream import Close, _send_events
from support_ops.db.models import OperatorSession, Role, User
from support_ops.llm.base import ModelRequest, ModelResponse
from support_ops.llm.scripted import call, say

from .factories import Tenant, access_token
from .harness import Harness, RecordingProvider

SCRIPT = [call(("get_customer", {}), ("list_orders", {})), say("Done.")]


@pytest.fixture
async def stream_url(app: FastAPI) -> AsyncIterator[str]:
    listener = socket.create_server(("127.0.0.1", 0))
    # The app fixture already runs the application's lifespan.
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, lifespan="off"))
    task = asyncio.create_task(server.serve(sockets=[listener]))
    yield f"ws://127.0.0.1:{listener.getsockname()[1]}/v1/runs"
    server.should_exit = True
    await task


def token(tenant: Tenant, role: Role = Role.VIEWER) -> str:
    return access_token(tenant.settings, tenant.users[role])


@asynccontextmanager
async def subscribe(
    url: str, run_id: uuid.UUID, access_token: str, after: int = 0
) -> AsyncIterator[ClientConnection]:
    async with connect(f"{url}/{run_id}/events/stream") as websocket:
        await websocket.send(json.dumps({"token": access_token, "after": after}))
        yield websocket


async def receive(websocket: ClientConnection, count: int) -> list[dict[str, Any]]:
    async with asyncio.timeout(45):
        return [json.loads(await websocket.recv()) for _ in range(count)]


async def drain(websocket: ClientConnection) -> tuple[list[dict[str, Any]], int]:
    """Everything up to the close, and the close code."""
    events = []
    async with asyncio.timeout(45):
        try:
            while True:
                events.append(json.loads(await websocket.recv()))
        except ConnectionClosed as closed:
            return events, closed.rcvd.code if closed.rcvd else 1006


async def test_a_finished_run_is_replayed_completely(
    stream_url: str, harness: Harness, org_a: Tenant
) -> None:
    run = await harness.play(SCRIPT)

    async with subscribe(stream_url, run.id, token(org_a)) as websocket:
        events, code = await drain(websocket)

    assert code == 1000
    assert [event["seq"] for event in events] == list(range(1, run.last_event_seq + 1))
    assert [event["type"] for event in events] == await harness.event_types(run.id)


async def test_reconnecting_with_a_cursor_neither_loses_nor_repeats_events(
    stream_url: str, harness: Harness, org_a: Tenant
) -> None:
    """The client drops out while the run is active and comes back after it has moved on."""
    reached, proceed = asyncio.Event(), asyncio.Event()

    class PausingProvider(RecordingProvider):
        async def generate(self, request: ModelRequest) -> ModelResponse:
            if len(request.messages) > 1:
                reached.set()
                await proceed.wait()
            return await super().generate(request)

    run_id = await harness.start()
    async with subscribe(stream_url, run_id, token(org_a)) as websocket:
        worker = asyncio.create_task(harness.worker(PausingProvider(SCRIPT)).run_until_idle())
        seen = await receive(websocket, 4)
    await reached.wait()
    async with subscribe(stream_url, run_id, token(org_a), after=seen[-1]["seq"]) as websocket:
        seen += await receive(websocket, 2)
        proceed.set()
        rest, code = await drain(websocket)
    await worker

    assert code == 1000
    run = await harness.run(run_id)
    assert [e["seq"] for e in seen + rest] == list(range(1, run.last_event_seq + 1))
    assert rest[-1]["type"] == "run.completed"


async def test_new_events_arrive_without_waiting_for_the_poll(
    stream_url: str, harness: Harness, org_a: Tenant
) -> None:
    assert harness.settings.stream_poll_seconds == 60  # longer than receive() waits
    run_id = await harness.start()

    async with subscribe(stream_url, run_id, token(org_a)) as websocket:
        await receive(websocket, 1)
        await harness.worker(RecordingProvider(SCRIPT)).run_until_idle()
        events, code = await drain(websocket)

    assert (events[-1]["type"], code) == ("run.completed", 1000)


async def test_streams_need_a_valid_token_for_the_right_organisation(
    stream_url: str, harness: Harness, org_a: Tenant, org_b: Tenant
) -> None:
    run_id = await harness.start()

    async def close_code(message: str) -> int:
        async with connect(f"{stream_url}/{run_id}/events/stream") as websocket:
            await websocket.send(message)
            events, code = await drain(websocket)
            assert events == []
            return code

    assert await close_code(json.dumps({"token": "forged"})) == 4401
    assert await close_code(json.dumps({"token": token(org_b, Role.ADMIN)})) == 4404
    assert await close_code("not json") == 4400
    assert await close_code(json.dumps({"token": token(org_a), "after": -1})) == 4400


async def test_a_client_that_never_authenticates_is_disconnected(
    stream_url: str, harness: Harness
) -> None:
    run_id = await harness.start()

    async with connect(f"{stream_url}/{run_id}/events/stream") as websocket:
        assert await drain(websocket) == ([], 4401)


async def test_a_browser_gets_a_token_that_only_opens_one_stream(
    client: httpx.AsyncClient, stream_url: str, harness: Harness, org_a: Tenant, org_b: Tenant
) -> None:
    run, other = await harness.play(SCRIPT), await harness.play(SCRIPT)
    path = f"/v1/runs/{run.id}/stream-token"
    outsider = await client.post(path, headers=org_b.headers(Role.ADMIN))
    issued = await client.post(path, headers=org_a.headers(Role.VIEWER))
    narrow = issued.json()["token"]

    assert outsider.status_code == 404
    async with subscribe(stream_url, run.id, narrow) as websocket:
        events, code = await drain(websocket)
    assert (len(events), code) == (run.last_event_seq, 1000)
    async with subscribe(stream_url, other.id, narrow) as websocket:
        assert await drain(websocket) == ([], 4401)
    as_access_token = await client.get("/v1/auth/me", headers={"Authorization": f"Bearer {narrow}"})
    assert as_access_token.status_code == 401


async def test_only_listed_origins_can_open_a_stream_from_a_browser(
    stream_url: str, harness: Harness, org_a: Tenant
) -> None:
    run = await harness.play(SCRIPT)
    url = f"{stream_url}/{run.id}/events/stream"

    with pytest.raises(InvalidStatus) as refused:
        async with connect(url, origin=Origin("https://evil.example")):
            pass
    assert refused.value.response.status_code == 403

    async with connect(url, origin=Origin("https://console.example")) as websocket:
        await websocket.send(json.dumps({"token": token(org_a)}))
        _, code = await drain(websocket)
    assert code == 1000


@pytest.mark.parametrize(
    "ending",
    [update(User).values(is_active=False), update(OperatorSession).values(ended_at=func.now())],
    ids=["deactivated", "logged_out"],
)
async def test_an_operator_whose_access_ends_loses_an_open_stream(
    stream_url: str, harness: Harness, org_a: Tenant, ending: Update
) -> None:
    run_id = await harness.start()

    async with subscribe(stream_url, run_id, token(org_a)) as websocket:
        await receive(websocket, 1)
        async with harness.db.org_session(org_a.org.id) as session:
            await session.execute(ending)
        await harness.worker(RecordingProvider(SCRIPT)).run_until_idle()

        assert await drain(websocket) == ([], 4401)


async def test_the_number_of_streams_is_limited(
    stream_url: str, harness: Harness, org_a: Tenant
) -> None:
    run_id = await harness.start()

    async with (
        subscribe(stream_url, run_id, token(org_a)) as first,
        subscribe(stream_url, run_id, token(org_a)) as second,
    ):
        await receive(first, 1)
        await receive(second, 1)
        async with connect(f"{stream_url}/{run_id}/events/stream") as third:
            assert await drain(third) == ([], 4429)


async def test_a_client_that_stops_reading_is_disconnected(
    app: FastAPI, harness: Harness, org_a: Tenant
) -> None:
    class StuckWebSocket:
        async def send_text(self, _: str) -> None:
            await asyncio.Event().wait()

    run = await harness.play(SCRIPT)
    state: AppState = app.state.support_ops
    settings = state.settings.model_copy(update={"stream_send_timeout_seconds": 0.05})
    claims = state.tokens.verify(token(org_a))

    async with asyncio.timeout(5):
        code = await _send_events(
            cast(WebSocket, StuckWebSocket()), replace(state, settings=settings), claims, run.id, 0
        )

    assert code is Close.TOO_SLOW
