"""Held actions and the decisions about them."""

import uuid
from datetime import datetime
from typing import Any, Literal, Self

from fastapi import APIRouter
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select

from support_ops.api.deps import Approver, SessionDep, StateDep, Viewer
from support_ops.api.pagination import Before, Limit, Page, older_than
from support_ops.db.models import Approval, ApprovalStatus, ToolCall
from support_ops.errors import NotFoundError
from support_ops.services.approvals import ApprovalDecision, decide
from support_ops.text import InputObject, InputText

router = APIRouter(prefix="/v1/approvals", tags=["approvals"])


class DecisionRequest(BaseModel):
    """``edit`` approves the action with different arguments."""

    decision: Literal["approve", "edit", "reject"]
    note: InputText | None = Field(default=None, max_length=1_000)
    arguments: InputObject | None = None

    @model_validator(mode="after")
    def _arguments_only_when_editing(self) -> Self:
        if (self.decision == "edit") != (self.arguments is not None):
            raise ValueError("send arguments with the edit decision, and only then")
        return self


class ApprovalResponse(BaseModel):
    id: uuid.UUID
    run_id: uuid.UUID
    status: ApprovalStatus
    tool_name: str
    reason: str
    proposed_arguments: Any
    final_arguments: dict[str, Any] | None
    edited: bool
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    note: str | None
    created_at: datetime


def _response(approval: Approval, call: ToolCall) -> ApprovalResponse:
    return ApprovalResponse(
        id=approval.id,
        run_id=approval.run_id,
        status=approval.status,
        tool_name=call.tool_name,
        reason=approval.reason,
        proposed_arguments=call.arguments,
        final_arguments=approval.final_arguments,
        edited=approval.edited,
        decided_by=approval.decided_by,
        decided_at=approval.decided_at,
        note=approval.note,
        created_at=approval.created_at,
    )


@router.get("")
async def list_approvals(
    _: Viewer,
    session: SessionDep,
    status: ApprovalStatus | None = None,
    before: Before = None,
    limit: Limit = 50,
) -> Page[ApprovalResponse]:
    query = (
        select(Approval, ToolCall)
        .join(ToolCall, ToolCall.id == Approval.tool_call_id)
        .order_by(Approval.created_at.desc(), Approval.id.desc())
        .limit(limit)
    )
    if status:
        query = query.where(Approval.status == status)
    if before:
        query = query.where(older_than(Approval.created_at, Approval.id, before))
    items = [_response(approval, call) for approval, call in (await session.execute(query)).all()]
    return Page(items=items, next=items[-1].id if len(items) == limit else None)


@router.get("/{approval_id}")
async def get_approval(approval_id: uuid.UUID, _: Viewer, session: SessionDep) -> ApprovalResponse:
    query = (
        select(Approval, ToolCall)
        .join(ToolCall, ToolCall.id == Approval.tool_call_id)
        .where(Approval.id == approval_id)
    )
    row = (await session.execute(query)).one_or_none()
    if row is None:
        raise NotFoundError("There is no such approval.")
    return _response(row.Approval, row.ToolCall)


@router.post("/{approval_id}/decision")
async def decide_approval(
    approval_id: uuid.UUID,
    body: DecisionRequest,
    principal: Approver,
    state: StateDep,
    session: SessionDep,
) -> ApprovalResponse:
    """Approve, edit or reject. The run continues in the background."""
    approval, call = await decide(
        session,
        principal,
        state.tools,
        approval_id,
        ApprovalDecision(
            verdict="reject" if body.decision == "reject" else "approve",
            note=body.note,
            edited_arguments=body.arguments,
        ),
    )
    return _response(approval, call)
