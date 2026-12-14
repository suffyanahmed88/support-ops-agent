"""A stand-in for a payment provider. It moves no money.

Its ledger is a table of its own, written in its own transaction, so it behaves like a
separate system: it remembers a refund even if our process dies before hearing about it.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from support_ops.db.models import SandboxRefund
from support_ops.db.session import Database
from support_ops.payments.gateway import RefundReceipt, RefundRejectedError, RefundRequest


class SandboxGateway:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def refund(self, request: RefundRequest) -> RefundReceipt:
        async with self._db.org_session(request.account_id) as session:
            await session.execute(
                insert(SandboxRefund)
                .values(
                    org_id=request.account_id,
                    idempotency_key=request.idempotency_key,
                    order_number=request.order_number,
                    amount_cents=request.amount_cents,
                    currency=request.currency,
                    reference=f"sandbox_{uuid.uuid4().hex}",
                )
                .on_conflict_do_nothing()
            )
            recorded = (
                await session.scalars(
                    select(SandboxRefund).where(
                        SandboxRefund.idempotency_key == request.idempotency_key
                    )
                )
            ).one()
        if (recorded.order_number, recorded.amount_cents, recorded.currency) != (
            request.order_number,
            request.amount_cents,
            request.currency,
        ):
            raise RefundRejectedError("The idempotency key belongs to a different refund.")
        return RefundReceipt(reference=recorded.reference)
