"""Agent runs and their events."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from support_ops.agent.states import CallStatus, RunStatus
from support_ops.api.deps import Agent, ClaimsDep, SessionDep, SnapshotDep, StateDep, Viewer
from support_ops.api.pagination import Before, Limit, Page, older_than
from support_ops.db.models import Run, RunStep, ToolCall
from support_ops.errors import NotFoundError
from support_ops.services.events import read_events
from support_ops.services.runs import start_run

router = APIRouter(prefix="/v1", tags=["runs"])


class _FromRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RunSummary(_FromRow):
    id: uuid.UUID
    ticket_id: uuid.UUID
    status: RunStatus
    stop_reason: str | None
    summary: str | None
    provider: str
    steps_used: int
    max_steps: int
    input_tokens: int
    output_tokens: int
    max_tokens: int
    # An estimate. Null when the price of the model is not known.
    cost_usd: Decimal | None
    last_event_seq: int
    created_at: datetime
    finished_at: datetime | None


class ToolCallResponse(_FromRow):
    id: uuid.UUID
    tool_name: str
    arguments: Any
    status: CallStatus
    policy_outcome: str | None
    policy_rule: str | None
    result: dict[str, Any] | None


class _Step(_FromRow):
    position: int
    text: str
    provider: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: Decimal | None


class StepResponse(_Step):
    tool_calls: list[ToolCallResponse]


class RunDetail(RunSummary):
    steps: list[StepResponse]


class EventResponse(_FromRow):
    seq: int
    type: str
    data: dict[str, Any]
    created_at: datetime


@router.post("/tickets/{ticket_id}/runs", status_code=202)
async def create_run(
    ticket_id: uuid.UUID, principal: Agent, state: StateDep, session: SessionDep
) -> RunSummary:
    """Queue the agent to work on a ticket."""
    state.run_starts.hit(principal.org_id)
    run = await start_run(
        session, principal, ticket_id, provider=state.provider_name, settings=state.settings
    )
    return RunSummary.model_validate(run)


@router.get("/runs")
async def list_runs(
    _: Viewer,
    session: SessionDep,
    status: RunStatus | None = None,
    ticket_id: uuid.UUID | None = None,
    before: Before = None,
    limit: Limit = 50,
) -> Page[RunSummary]:
    query = select(Run).order_by(Run.created_at.desc(), Run.id.desc()).limit(limit)
    if status:
        query = query.where(Run.status == status)
    if ticket_id:
        query = query.where(Run.ticket_id == ticket_id)
    if before:
        query = query.where(older_than(Run.created_at, Run.id, before))
    items = [RunSummary.model_validate(run) for run in await session.scalars(query)]
    return Page(items=items, next=items[-1].id if len(items) == limit else None)


@router.get("/runs/{run_id}")
async def get_run(run_id: uuid.UUID, _: Viewer, session: SnapshotDep) -> RunDetail:
    """A run with everything the agent said, proposed and was allowed to do."""
    run = await _find_run(session, run_id)
    steps = (
        await session.scalars(
            select(RunStep).where(RunStep.run_id == run.id).order_by(RunStep.position)
        )
    ).all()
    calls: dict[uuid.UUID, list[ToolCallResponse]] = {step.id: [] for step in steps}
    for call in await session.scalars(
        select(ToolCall).where(ToolCall.run_id == run.id).order_by(ToolCall.position)
    ):
        calls[call.step_id].append(ToolCallResponse.model_validate(call))
    return RunDetail(
        **RunSummary.model_validate(run).model_dump(),
        steps=[
            StepResponse(**_Step.model_validate(step).model_dump(), tool_calls=calls[step.id])
            for step in steps
        ],
    )


class StreamTokenResponse(BaseModel):
    token: str


@router.post("/runs/{run_id}/stream-token")
async def create_stream_token(
    run_id: uuid.UUID, _: Viewer, claims: ClaimsDep, state: StateDep, session: SessionDep
) -> StreamTokenResponse:
    """A token that a browser can use to open the event stream of this run."""
    await _find_run(session, run_id)
    return StreamTokenResponse(token=state.tokens.issue_for_stream(claims, run_id))


@router.get("/runs/{run_id}/events")
async def list_events(
    run_id: uuid.UUID,
    _: Viewer,
    session: SessionDep,
    after: Annotated[int, Query(ge=0)] = 0,
    limit: Limit = 100,
) -> list[EventResponse]:
    """Events after a cursor, oldest first."""
    await _find_run(session, run_id)
    events = await read_events(session, run_id, after=after, limit=limit)
    return [EventResponse.model_validate(event) for event in events]


async def _find_run(session: AsyncSession, run_id: uuid.UUID) -> Run:
    run = await session.get(Run, run_id)
    if run is None:
        raise NotFoundError("There is no such run.")
    return run
