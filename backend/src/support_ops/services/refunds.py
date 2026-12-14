"""Refunds: an external side effect with a transactional record.

1. ``reserve`` runs in the transaction that authorises the refund. It writes a pending
   refund with its idempotency key and counts the amount against the order.
2. ``send`` calls the payment provider with no transaction open.
3. ``succeed`` or ``fail`` records the answer.

After a crash anywhere in between, the pending record is found again and step 2 is
repeated with the same key.
"""

import uuid
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from support_ops.db.base import JsonObject
from support_ops.db.models import Customer, Order, Organization, Refund, RefundStatus
from support_ops.payments.gateway import RefundRequest
from support_ops.policy import engine


async def describe(
    session: AsyncSession,
    customer_id: uuid.UUID,
    *,
    order_number: str,
    amount_cents: int,
    window_days: int,
) -> engine.Refund:
    """Collect the facts for the policy, and lock them until the transaction ends.

    Locking the customer makes concurrent runs take turns. Two refunds that are each
    within the customer's limit cannot both be judged before either is recorded.
    """
    await session.execute(select(Customer.id).where(Customer.id == customer_id).with_for_update())
    order = await _lock_order(session, customer_id, order_number)
    recently_refunded = await session.scalar(
        select(func.coalesce(func.sum(Refund.amount_cents), 0)).where(
            Refund.customer_id == customer_id,
            Refund.status != RefundStatus.FAILED,
            Refund.created_at > func.now() - timedelta(days=window_days),
        )
    )
    age_days = 0
    if order is not None:
        now = (await session.scalars(select(func.now()))).one()
        age_days = (now - order.placed_at).days
    return engine.Refund(
        amount_cents=amount_cents,
        refundable_cents=order.total_cents - order.refunded_cents if order else None,
        order_age_days=age_days,
        recently_refunded_cents=int(recently_refunded or 0),
    )


async def reserve(
    session: AsyncSession,
    customer_id: uuid.UUID,
    call_id: uuid.UUID,
    *,
    order_number: str,
    amount_cents: int,
    reason: str,
) -> None:
    order = await _lock_order(session, customer_id, order_number)
    if order is None:
        raise LookupError("the order disappeared after the policy check")
    order.refunded_cents += amount_cents
    session.add(
        Refund(
            org_id=order.org_id,
            order_id=order.id,
            customer_id=customer_id,
            tool_call_id=call_id,
            idempotency_key=f"refund-{call_id}",
            amount_cents=amount_cents,
            reason=reason,
            status=RefundStatus.PENDING,
        )
    )


async def pending_request(session: AsyncSession, call_id: uuid.UUID) -> RefundRequest:
    """What to send to the provider. Built from the record only, so a retry is identical."""
    row = (
        await session.execute(
            select(Refund, Order.number, Organization.currency)
            .join(Order, Order.id == Refund.order_id)
            .join(Organization, Organization.id == Refund.org_id)
            .where(Refund.tool_call_id == call_id, Refund.status == RefundStatus.PENDING)
        )
    ).one()
    refund: Refund = row.Refund
    return RefundRequest(
        account_id=refund.org_id,
        idempotency_key=refund.idempotency_key,
        order_number=row.number,
        amount_cents=refund.amount_cents,
        currency=row.currency,
    )


async def succeed(session: AsyncSession, call_id: uuid.UUID, reference: str) -> JsonObject:
    refund = await _pending(session, call_id)
    refund.status = RefundStatus.SUCCEEDED
    refund.gateway_reference = reference
    refund.settled_at = func.now()
    return {"status": "refunded", "amount_cents": refund.amount_cents}


async def fail(session: AsyncSession, call_id: uuid.UUID) -> None:
    """The provider refused, so the amount becomes refundable again."""
    refund = await _pending(session, call_id)
    order = (
        await session.scalars(select(Order).where(Order.id == refund.order_id).with_for_update())
    ).one()
    order.refunded_cents -= refund.amount_cents
    refund.status = RefundStatus.FAILED
    refund.settled_at = func.now()


async def abandon(session: AsyncSession, call_id: uuid.UUID) -> None:
    """Give up without knowing the outcome. The amount stays reserved until a person checks."""
    (await _pending(session, call_id)).status = RefundStatus.UNRESOLVED


async def _pending(session: AsyncSession, call_id: uuid.UUID) -> Refund:
    return (
        await session.scalars(
            select(Refund)
            .where(Refund.tool_call_id == call_id, Refund.status == RefundStatus.PENDING)
            .with_for_update()
        )
    ).one()


async def _lock_order(
    session: AsyncSession, customer_id: uuid.UUID, order_number: str
) -> Order | None:
    order: Order | None = await session.scalar(
        select(Order)
        .where(Order.customer_id == customer_id, Order.number == order_number)
        .with_for_update()
    )
    return order
