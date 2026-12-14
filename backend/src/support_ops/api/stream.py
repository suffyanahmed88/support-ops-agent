"""Live run events over a WebSocket, with replay.

Protocol:

1. The client connects and sends ``{"token": "<token>", "after": <last seq seen>}``, with an
   access token or with one made for this stream (``POST /v1/runs/{id}/stream-token``).
   The token travels in a message and not in the URL, because URLs end up in access logs
   and browser history. Nothing is accepted from a cookie, so another site cannot open an
   authenticated stream on a visitor's behalf. A browser on an origin that is not on the
   list is turned away before that.
2. The server sends every event after the cursor, first the stored ones and then new ones
   as they are committed. Both come from the same query, so there is no seam between
   replay and live where an event could be lost or repeated.
3. After the last event of a finished run the server closes with code 1000. After any
   other close, the client reconnects with the ``seq`` of the last event it handled.
"""

import asyncio
import uuid
from datetime import UTC, datetime
from enum import IntEnum

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from support_ops.agent.states import ACTIVE_RUN_STATUSES
from support_ops.api.deps import AppState, get_state
from support_ops.api.runs import EventResponse
from support_ops.auth.principal import load_principal
from support_ops.auth.sessions import find_session
from support_ops.auth.tokens import TokenClaims
from support_ops.db.models import Run
from support_ops.errors import AuthenticationError
from support_ops.services.events import MAX_EVENTS_PER_READ, read_events

router = APIRouter()


class Close(IntEnum):
    FINISHED = 1000
    BAD_REQUEST = 4400
    UNAUTHENTICATED = 4401
    NOT_FOUND = 4404
    TOO_SLOW = 4408
    TOO_MANY = 4429


class Subscribe(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: SecretStr = Field(max_length=2_000)
    after: int = Field(default=0, ge=0)


@router.websocket("/v1/runs/{run_id}/events/stream")
async def stream_events(websocket: WebSocket, run_id: uuid.UUID) -> None:
    state = get_state(websocket)
    # Only browsers send this header, and a page cannot forge it.
    origin = websocket.headers.get("origin")
    if origin is not None and origin not in state.settings.cors_origins:
        await websocket.close()  # before accepting, so the handshake is answered with 403
        return
    await websocket.accept()
    if state.streams.locked():
        await websocket.close(Close.TOO_MANY, "too many open streams")
        return
    async with state.streams:
        try:
            code = await _serve(websocket, state, run_id)
        except WebSocketDisconnect:
            return
        try:
            async with asyncio.timeout(state.settings.stream_send_timeout_seconds):
                await websocket.close(code, code.name.lower())
        except (TimeoutError, RuntimeError, WebSocketDisconnect):
            return  # the client is already gone


async def _serve(websocket: WebSocket, state: AppState, run_id: uuid.UUID) -> Close:
    try:
        async with asyncio.timeout(state.settings.stream_auth_timeout_seconds):
            subscribe = Subscribe.model_validate_json(await websocket.receive_text())
        claims = state.tokens.verify_for_stream(subscribe.token.get_secret_value(), run_id)
        await load_principal(state.db, claims)
    except (ValidationError, KeyError):
        return Close.BAD_REQUEST
    except (AuthenticationError, TimeoutError):
        return Close.UNAUTHENTICATED

    sender = asyncio.create_task(_send_events(websocket, state, claims, run_id, subscribe.after))
    receiver = asyncio.create_task(_discard_until_disconnect(websocket))
    tasks = {sender, receiver}
    try:
        # A stream does not outlive the token it was opened with.
        remaining = (claims.expires_at - datetime.now(UTC)).total_seconds()
        done, _ = await asyncio.wait(tasks, timeout=remaining, return_when=asyncio.FIRST_COMPLETED)
        if receiver in done:
            raise WebSocketDisconnect
        return sender.result() if sender in done else Close.UNAUTHENTICATED
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def _send_events(
    websocket: WebSocket, state: AppState, claims: TokenClaims, run_id: uuid.UUID, cursor: int
) -> Close:
    """Send events until the run has ended.

    At most one page of events is in memory per client. A client that stops reading blocks
    its own ``send`` until that times out; it never makes the server queue events.
    """
    with state.notifier.subscribe(run_id) as changed:
        while True:
            changed.clear()
            async with state.db.org_session(claims.org_id) as session:
                operator = await find_session(session, claims)
                run = await session.get(Run, run_id)
                events = await read_events(session, run_id, after=cursor)
            if operator is None:
                return Close.UNAUTHENTICATED
            if run is None:
                return Close.NOT_FOUND
            try:
                for event in events:
                    async with asyncio.timeout(state.settings.stream_send_timeout_seconds):
                        await websocket.send_text(
                            EventResponse.model_validate(event).model_dump_json()
                        )
                    cursor = event.seq
            except TimeoutError:
                return Close.TOO_SLOW
            if len(events) == MAX_EVENTS_PER_READ:
                continue
            if run.status not in ACTIVE_RUN_STATUSES:
                return Close.FINISHED
            try:
                async with asyncio.timeout(state.settings.stream_poll_seconds):
                    await changed.wait()
            except TimeoutError:
                pass


async def _discard_until_disconnect(websocket: WebSocket) -> None:
    while (await websocket.receive())["type"] != "websocket.disconnect":
        pass
