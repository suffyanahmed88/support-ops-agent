"""The organisation's policy rules."""

from typing import Annotated, Self

from fastapi import APIRouter
from pydantic import BaseModel, Field, StringConstraints, model_validator

from support_ops.api.deps import Admin, SessionDep, Viewer
from support_ops.policy.engine import Rules
from support_ops.services.policy_rules import load_rules, replace_rules, rules_as_json

router = APIRouter(prefix="/v1/policy", tags=["policy"])

Cents = Annotated[int, Field(ge=0, le=100_000_000)]
Domain = Annotated[
    str,
    StringConstraints(
        to_lower=True, max_length=253, pattern=r"^([a-zA-Z0-9-]+\.)+[a-zA-Z][a-zA-Z0-9-]+$"
    ),
]


class PolicyRules(BaseModel):
    auto_refund_limit_cents: Cents
    max_refund_cents: Cents
    refund_window_days: int = Field(ge=1, le=365)
    max_order_age_days: int = Field(ge=0, le=3650)
    auto_reply: bool
    max_auto_replies_per_run: int = Field(ge=0, le=10)
    allowed_link_domains: list[Domain] = Field(max_length=50)

    @model_validator(mode="after")
    def _limits_are_ordered(self) -> Self:
        if self.auto_refund_limit_cents > self.max_refund_cents:
            raise ValueError("auto_refund_limit_cents may not exceed max_refund_cents")
        return self


@router.get("")
async def get_policy(_: Viewer, session: SessionDep) -> PolicyRules:
    return PolicyRules.model_validate(rules_as_json(await load_rules(session)))


@router.put("")
async def put_policy(body: PolicyRules, principal: Admin, session: SessionDep) -> PolicyRules:
    """Replace the rules. Actions that are waiting or approved are checked against the new ones."""
    values = body.model_dump()
    domains = frozenset(values.pop("allowed_link_domains"))
    await replace_rules(session, principal, Rules(**values, allowed_link_domains=domains))
    return body
