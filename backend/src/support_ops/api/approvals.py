"""Held actions and the decisions about them."""

import uuid
from datetime import datetime
from typing import Any, Literal, Self

from fastapi import APIRouter
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import Row, Select, and_, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from support_ops.api.deps import Approver, SessionDep, StateDep, Viewer
from support_ops.api.pagination import Before, Limit, Page, older_than
from support_ops.db.models import (
    Approval,
    ApprovalStatus,
    Customer,
    Order,
    Organization,
    Run,
    Ticket,
    ToolCall,
    User,
)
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


class OrderFacts(BaseModel):
    """The order as it is now, not as the model described it."""

    number: str
    description: str
    placed_at: datetime
    total_cents: int
    refunded_cents: int


class ApprovalResponse(BaseModel):
    """Everything a person needs in order to decide, read from the database."""

    id: uuid.UUID
    run_id: uuid.UUID
    ticket_id: uuid.UUID
    ticket_subject: str
    customer_name: str
    customer_email: str
    status: ApprovalStatus
    tool_name: str
    # The rule that held the action, and the same in words.
    policy_rule: str | None
    reason: str
    proposed_arguments: Any
    final_arguments: dict[str, Any] | None
    currency: str
    # None when the arguments name no order, or none of this customer's.
    order: OrderFacts | None
    edited: bool
    decided_by: uuid.UUID | None
    decided_by_name: str | None
    decided_at: datetime | None
    note: str | None
    created_at: datetime


def _select() -> Select[Approval, ToolCall, Ticket, Customer, str, Order, str]:
    arguments = func.coalesce(Approval.final_arguments, ToolCall.arguments, type_=JSONB)
    return (
        select(
            Approval, ToolCall, Ticket, Customer, Organization.currency, Order, User.display_name
        )
        .join(ToolCall, ToolCall.id == Approval.tool_call_id)
        .join(Run, Run.id == Approval.run_id)
        .join(Ticket, Ticket.id == Run.ticket_id)
        .join(Customer, Customer.id == Ticket.customer_id)
        .join(Organization, Organization.id == Approval.org_id)
        .outerjoin(
            Order,
            and_(
                Order.customer_id == Ticket.customer_id,
                Order.number == arguments["order_number"].astext,
            ),
        )
        .outerjoin(User, User.id == Approval.decided_by)
    )


def _response(
    row: Row[Approval, ToolCall, Ticket, Customer, str, Order, str],
) -> ApprovalResponse:
    # The order and the name come from outer joins, so either can be None.
    approval, call, ticket, customer, currency, order, decided_by_name = row
    return ApprovalResponse(
        id=approval.id,
        run_id=approval.run_id,
        ticket_id=ticket.id,
        ticket_subject=ticket.subject,
        customer_name=customer.name,
        customer_email=customer.email,
        status=approval.status,
        tool_name=call.tool_name,
        policy_rule=call.policy_rule,
        reason=approval.reason,
        proposed_arguments=call.arguments,
        final_arguments=approval.final_arguments,
        currency=currency,
        order=OrderFacts.model_validate(order, from_attributes=True) if order else None,
        edited=approval.edited,
        decided_by=approval.decided_by,
        decided_by_name=decided_by_name,
        decided_at=approval.decided_at,
        note=approval.note,
        created_at=approval.created_at,
    )


@router.get("")
async def list_approvals(
    _: Viewer,
    session: SessionDep,
    status: ApprovalStatus | None = None,
    run_id: uuid.UUID | None = None,
    before: Before = None,
    limit: Limit = 50,
) -> Page[ApprovalResponse]:
    query = _select().order_by(Approval.created_at.desc(), Approval.id.desc()).limit(limit)
    if status:
        query = query.where(Approval.status == status)
    if run_id:
        query = query.where(Approval.run_id == run_id)
    if before:
        query = query.where(older_than(Approval.created_at, Approval.id, before))
    items = [_response(row) for row in (await session.execute(query)).all()]
    return Page(items=items, next=items[-1].id if len(items) == limit else None)


@router.get("/{approval_id}")
async def get_approval(approval_id: uuid.UUID, _: Viewer, session: SessionDep) -> ApprovalResponse:
    return await _find(session, approval_id)


@router.post("/{approval_id}/decision")
async def decide_approval(
    approval_id: uuid.UUID,
    body: DecisionRequest,
    principal: Approver,
    state: StateDep,
    session: SessionDep,
) -> ApprovalResponse:
    """Approve, edit or reject. The run continues in the background."""
    await decide(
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
    return await _find(session, approval_id)


async def _find(session: AsyncSession, approval_id: uuid.UUID) -> ApprovalResponse:
    row = (await session.execute(_select().where(Approval.id == approval_id))).one_or_none()
    if row is None:
        raise NotFoundError("There is no such approval.")
    return _response(row)
