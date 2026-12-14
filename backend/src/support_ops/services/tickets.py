"""Opening tickets."""

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from support_ops.auth.principal import Principal
from support_ops.db.models import Customer, Ticket, TicketStatus
from support_ops.errors import ConflictError, UnprocessableError
from support_ops.services.audit import Actor, record_audit


@dataclass(frozen=True)
class NewTicket:
    customer_email: str
    subject: str
    body: str
    idempotency_key: str | None = None


async def open_ticket(
    session: AsyncSession, principal: Principal, new: NewTicket
) -> tuple[Ticket, Customer, bool]:
    """Create a ticket, or return the one an earlier request with the same key created."""
    customer = await session.scalar(
        select(Customer).where(Customer.email == new.customer_email.strip().lower())
    )
    if customer is None:
        raise UnprocessableError("No customer has this email address.", code="unknown_customer")

    ticket_id = await session.scalar(
        insert(Ticket)
        .values(
            id=uuid.uuid4(),
            org_id=principal.org_id,
            customer_id=customer.id,
            created_by=principal.user_id,
            idempotency_key=new.idempotency_key,
            subject=new.subject,
            body=new.body,
            status=TicketStatus.OPEN,
        )
        .on_conflict_do_nothing(index_elements=["org_id", "idempotency_key"])
        .returning(Ticket.id)
    )
    if ticket_id is not None:
        record_audit(
            session,
            principal.org_id,
            Actor.user(principal.user_id),
            "ticket.created",
            ("ticket", ticket_id),
        )
        return await session.get_one(Ticket, ticket_id), customer, True

    existing = (
        await session.scalars(select(Ticket).where(Ticket.idempotency_key == new.idempotency_key))
    ).one()
    if (existing.customer_id, existing.subject, existing.body) != (
        customer.id,
        new.subject,
        new.body,
    ):
        raise ConflictError(
            "This idempotency key was already used for a different ticket.",
            code="idempotency_key_reused",
        )
    return existing, customer, False
