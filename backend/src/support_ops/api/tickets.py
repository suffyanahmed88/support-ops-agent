"""Support tickets."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Header, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from support_ops.api.deps import Agent, SessionDep, StateDep, Viewer
from support_ops.api.pagination import Before, Limit, Page, older_than
from support_ops.db.models import Customer, Ticket, TicketReply, TicketStatus
from support_ops.errors import NotFoundError
from support_ops.services.tickets import NewTicket, open_ticket
from support_ops.text import InputText

router = APIRouter(prefix="/v1/tickets", tags=["tickets"])


class TicketRequest(BaseModel):
    customer_email: InputText = Field(min_length=3, max_length=254)
    subject: Annotated[
        InputText, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    body: Annotated[
        InputText, StringConstraints(strip_whitespace=True, min_length=1, max_length=10_000)
    ]


class TicketSummary(BaseModel):
    id: uuid.UUID
    subject: str
    status: TicketStatus
    customer_name: str
    created_at: datetime


class ReplyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    run_id: uuid.UUID
    body: str
    created_at: datetime


class TicketDetail(TicketSummary):
    customer_email: str
    body: str
    assigned_team: str | None
    escalation_summary: str | None
    # Recorded, oldest first. Delivering them to the customer is not implemented.
    replies: list[ReplyResponse]


def _summary(ticket: Ticket, customer: Customer) -> TicketSummary:
    return TicketSummary(
        id=ticket.id,
        subject=ticket.subject,
        status=ticket.status,
        customer_name=customer.name,
        created_at=ticket.created_at,
    )


async def _detail(session: AsyncSession, ticket: Ticket, customer: Customer) -> TicketDetail:
    replies = await session.scalars(
        select(TicketReply)
        .where(TicketReply.ticket_id == ticket.id)
        .order_by(TicketReply.created_at, TicketReply.id)
    )
    return TicketDetail(
        **_summary(ticket, customer).model_dump(),
        customer_email=customer.email,
        body=ticket.body,
        assigned_team=ticket.assigned_team,
        escalation_summary=ticket.escalation_summary,
        replies=[ReplyResponse.model_validate(reply) for reply in replies],
    )


@router.post("", status_code=201)
async def create_ticket(
    body: TicketRequest,
    principal: Agent,
    state: StateDep,
    session: SessionDep,
    response: Response,
    idempotency_key: Annotated[str | None, Header(min_length=1, max_length=100)] = None,
) -> TicketDetail:
    """Open a ticket. Repeating a request with the same Idempotency-Key returns the first one."""
    state.ticket_intake.hit(principal.org_id)
    ticket, customer, created = await open_ticket(
        session, principal, NewTicket(**body.model_dump(), idempotency_key=idempotency_key)
    )
    if not created:
        response.status_code = 200
    return await _detail(session, ticket, customer)


@router.get("")
async def list_tickets(
    _: Viewer,
    session: SessionDep,
    status: TicketStatus | None = None,
    before: Before = None,
    limit: Limit = 50,
) -> Page[TicketSummary]:
    query = (
        select(Ticket, Customer)
        .join(Customer, Customer.id == Ticket.customer_id)
        .order_by(Ticket.created_at.desc(), Ticket.id.desc())
        .limit(limit)
    )
    if status:
        query = query.where(Ticket.status == status)
    if before:
        query = query.where(older_than(Ticket.created_at, Ticket.id, before))
    rows = (await session.execute(query)).all()
    items = [_summary(ticket, customer) for ticket, customer in rows]
    return Page(items=items, next=items[-1].id if len(items) == limit else None)


@router.get("/{ticket_id}")
async def get_ticket(ticket_id: uuid.UUID, _: Viewer, session: SessionDep) -> TicketDetail:
    query = (
        select(Ticket, Customer)
        .join(Customer, Customer.id == Ticket.customer_id)
        .where(Ticket.id == ticket_id)
    )
    row = (await session.execute(query)).one_or_none()
    if row is None:
        raise NotFoundError("There is no such ticket.")
    return await _detail(session, row.Ticket, row.Customer)
