"""The contract with a payment provider.

Idempotency is part of the contract. For one ``idempotency_key`` the provider must move
money at most once and answer repeated requests with the original receipt. The guarantee
that a refund is not paid twice rests on this; see docs/architecture.md.
"""

import uuid
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class RefundRequest:
    account_id: uuid.UUID
    idempotency_key: str
    order_number: str
    amount_cents: int
    currency: str


@dataclass(frozen=True)
class RefundReceipt:
    reference: str


class RefundRejectedError(Exception):
    """The provider refused, and no money moved."""


class GatewayUnavailableError(Exception):
    """No answer. The refund may or may not have happened."""


class PaymentGateway(Protocol):
    async def refund(self, request: RefundRequest) -> RefundReceipt:
        """Refund once per idempotency key. The caller enforces the timeout by cancelling."""
        ...
