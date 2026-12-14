"""Loading and changing an organisation's policy rules."""

import uuid
from dataclasses import asdict

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from support_ops.auth.principal import Principal
from support_ops.db.base import JsonObject
from support_ops.db.models import PolicySettings
from support_ops.policy.engine import Rules
from support_ops.services.audit import Actor, record_audit


def _to_rules(row: PolicySettings) -> Rules:
    return Rules(
        auto_refund_limit_cents=row.auto_refund_limit_cents,
        refund_window_days=row.refund_window_days,
        max_refund_cents=row.max_refund_cents,
        max_order_age_days=row.max_order_age_days,
        auto_reply=row.auto_reply,
        max_auto_replies_per_run=row.max_auto_replies_per_run,
        allowed_link_domains=frozenset(row.allowed_link_domains),
    )


def rules_as_json(rules: Rules) -> JsonObject:
    return asdict(rules) | {"allowed_link_domains": sorted(rules.allowed_link_domains)}


def add_rules(session: AsyncSession, org_id: uuid.UUID, rules: Rules) -> None:
    session.add(PolicySettings(org_id=org_id, **rules_as_json(rules)))


async def load_rules(session: AsyncSession) -> Rules:
    """The rules of the session's organisation. It fails if there are none, so nothing runs."""
    return _to_rules((await session.scalars(select(PolicySettings))).one())


async def replace_rules(session: AsyncSession, principal: Principal, rules: Rules) -> None:
    row = (await session.scalars(select(PolicySettings).with_for_update())).one()
    before = rules_as_json(_to_rules(row))
    after = rules_as_json(rules)
    for name, value in after.items():
        setattr(row, name, value)
    record_audit(
        session,
        principal.org_id,
        Actor.user(principal.user_id),
        "policy.changed",
        ("organization", principal.org_id),
        before=before,
        after=after,
    )
