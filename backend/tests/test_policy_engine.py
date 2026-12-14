from dataclasses import replace

import pytest

from support_ops.policy.engine import (
    Action,
    Escalate,
    Outcome,
    Read,
    Refund,
    Reply,
    evaluate,
)

from .factories import RULES

REFUND = Refund(
    amount_cents=2_000, refundable_cents=100_000, order_age_days=5, recently_refunded_cents=0
)


@pytest.mark.parametrize("action", [Read(), Escalate()])
def test_harmless_actions_are_allowed(action: Action) -> None:
    assert evaluate(action, RULES).outcome is Outcome.ALLOW


@pytest.mark.parametrize(
    ("refund", "outcome", "rule"),
    [
        (REFUND, Outcome.ALLOW, "refund.within_auto_limit"),
        (replace(REFUND, amount_cents=2_001), Outcome.NEEDS_APPROVAL, "refund.over_auto_limit"),
        (replace(REFUND, recently_refunded_cents=1), Outcome.NEEDS_APPROVAL, None),
        (replace(REFUND, order_age_days=91), Outcome.NEEDS_APPROVAL, "refund.old_order"),
        (replace(REFUND, amount_cents=50_000), Outcome.NEEDS_APPROVAL, None),
        (replace(REFUND, amount_cents=50_001), Outcome.DENY, "refund.over_maximum"),
        (replace(REFUND, refundable_cents=1_999), Outcome.DENY, "refund.exceeds_order"),
        (replace(REFUND, refundable_cents=None), Outcome.DENY, "refund.unknown_order"),
        (replace(REFUND, amount_cents=0), Outcome.DENY, "refund.not_positive"),
        (replace(REFUND, amount_cents=-5), Outcome.DENY, "refund.not_positive"),
    ],
)
def test_refund_rules(refund: Refund, outcome: Outcome, rule: str | None) -> None:
    decision = evaluate(refund, RULES)

    assert decision.outcome is outcome
    assert rule in (None, decision.rule)


@pytest.mark.parametrize(
    ("body", "outcome"),
    [
        ("We refunded $20.00. Sorry about that, e.g. the delay.", Outcome.ALLOW),
        ("See https://help.example/returns or docs.help.example.", Outcome.ALLOW),
        ("Reset it at https://evil.example/login", Outcome.NEEDS_APPROVAL),
        ("Reset it at evil.example", Outcome.NEEDS_APPROVAL),
        ("Go to https://help.example.evil.test", Outcome.NEEDS_APPROVAL),
        ("Go to https://nothelp.example", Outcome.NEEDS_APPROVAL),
        ("Go to http://203.0.113.9/login", Outcome.NEEDS_APPROVAL),
        ("Go to http://203.0.113.9/ or help.example", Outcome.NEEDS_APPROVAL),
        ("Go to 203.0.113.9", Outcome.NEEDS_APPROVAL),
        ("Go to http://intranet/ or help.example", Outcome.NEEDS_APPROVAL),
        ("Go to evil\u3002example", Outcome.NEEDS_APPROVAL),
        ("Write to thief@evil.example", Outcome.NEEDS_APPROVAL),
        ("Go to https://help.example@evil.test/", Outcome.NEEDS_APPROVAL),
    ],
)
def test_replies_with_unknown_links_need_a_person(body: str, outcome: Outcome) -> None:
    assert evaluate(Reply(body, replies_already_sent=0), RULES).outcome is outcome


def test_automatic_replies_are_limited_and_can_be_switched_off() -> None:
    second = evaluate(Reply("Hello", replies_already_sent=1), RULES)
    off = evaluate(Reply("Hello", replies_already_sent=0), replace(RULES, auto_reply=False))

    assert (second.outcome, second.rule) == (Outcome.NEEDS_APPROVAL, "reply.too_many")
    assert (off.outcome, off.rule) == (Outcome.NEEDS_APPROVAL, "reply.always_reviewed")
