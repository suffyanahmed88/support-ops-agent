"""The policy engine.

``evaluate`` is a pure function of a proposed action and the organisation's rules. The
facts inside an action (what is still refundable, what was refunded recently) come from
the database. Of everything in an action, only the reply text and the refund amount are
chosen by the model, and no value of either can make the engine more permissive.
"""

import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from typing import assert_never


class Outcome(StrEnum):
    ALLOW = "allow"
    NEEDS_APPROVAL = "needs_approval"
    DENY = "deny"


@dataclass(frozen=True)
class Decision:
    outcome: Outcome
    rule: str
    reason: str


@dataclass(frozen=True)
class Rules:
    """The limits an administrator sets. Amounts are in minor currency units."""

    # Refunds to one customer within ``refund_window_days`` that may run without a person.
    auto_refund_limit_cents: int
    refund_window_days: int
    # No refund above this, not even an approved one.
    max_refund_cents: int
    # Refunds for older orders always need a person.
    max_order_age_days: int
    auto_reply: bool
    max_auto_replies_per_run: int
    allowed_link_domains: frozenset[str]


@dataclass(frozen=True)
class Read:
    """Looks something up and changes nothing."""


@dataclass(frozen=True)
class Escalate:
    """Hands the ticket to a person."""


@dataclass(frozen=True)
class Reply:
    body: str
    replies_already_sent: int


@dataclass(frozen=True)
class Refund:
    amount_cents: int
    # None when the ticket's customer has no such order.
    refundable_cents: int | None
    order_age_days: int
    recently_refunded_cents: int


type Action = Read | Escalate | Reply | Refund


def evaluate(action: Action, rules: Rules) -> Decision:
    match action:
        case Read():
            return Decision(Outcome.ALLOW, "read.allowed", "Reading is always allowed.")
        case Escalate():
            return Decision(Outcome.ALLOW, "escalate.allowed", "Escalating is always allowed.")
        case Reply():
            return _evaluate_reply(action, rules)
        case Refund():
            return _evaluate_refund(action, rules)
        case _:
            assert_never(action)


def _evaluate_reply(reply: Reply, rules: Rules) -> Decision:
    if not rules.auto_reply:
        return Decision(
            Outcome.NEEDS_APPROVAL, "reply.always_reviewed", "Every reply needs a person."
        )
    if reply.replies_already_sent >= rules.max_auto_replies_per_run:
        return Decision(
            Outcome.NEEDS_APPROVAL, "reply.too_many", "This run already sent its automatic replies."
        )
    if not links_allowed(reply.body, rules.allowed_link_domains):
        return Decision(
            Outcome.NEEDS_APPROVAL,
            "reply.unknown_link",
            "The reply contains a link or address outside the allowed domains.",
        )
    return Decision(Outcome.ALLOW, "reply.allowed", "The reply has no unknown links.")


def _evaluate_refund(refund: Refund, rules: Rules) -> Decision:
    if refund.refundable_cents is None:
        return Decision(
            Outcome.DENY, "refund.unknown_order", "The ticket's customer has no such order."
        )
    if refund.amount_cents <= 0:
        return Decision(Outcome.DENY, "refund.not_positive", "The amount must be positive.")
    if refund.amount_cents > refund.refundable_cents:
        return Decision(
            Outcome.DENY,
            "refund.exceeds_order",
            f"Only {refund.refundable_cents} minor units of this order can still be refunded.",
        )
    if refund.amount_cents > rules.max_refund_cents:
        return Decision(
            Outcome.DENY, "refund.over_maximum", "The amount is above the organisation's maximum."
        )
    if refund.order_age_days > rules.max_order_age_days:
        return Decision(
            Outcome.NEEDS_APPROVAL, "refund.old_order", "The order is older than the usual limit."
        )
    # Counting earlier refunds stops a large refund from being split into small ones.
    if refund.recently_refunded_cents + refund.amount_cents > rules.auto_refund_limit_cents:
        return Decision(
            Outcome.NEEDS_APPROVAL,
            "refund.over_auto_limit",
            "With the customer's recent refunds, this is above the automatic limit.",
        )
    return Decision(Outcome.ALLOW, "refund.within_auto_limit", "Within the automatic limit.")


# Anything shaped like a host name, with or without a scheme: "example.com/reset",
# "https://example.com", "name@example.com". The final label must start with a letter,
# so amounts such as "20.00" do not match.
_HOST = re.compile(r"(?:[\w-]+\.)+(?:xn--[\w-]+|[^\W\d_][\w-]+)")
_IPV4 = re.compile(r"\d{1,3}(?:\.\d{1,3}){3}")
# The host of an explicit link, whatever it looks like: "http://localhost", "http://[::1]".
_LINK = re.compile(r"[a-z][a-z0-9+.-]*://(?:[^/\s?#]*@)?([^/\s?#:]*)", re.IGNORECASE)


def links_allowed(body: str, allowed_domains: frozenset[str]) -> bool:
    """Whether every link in ``body`` points to an allowed domain or one of its subdomains.

    Errs towards a person: text that merely looks like a host name needs approval too.
    """
    # Browsers treat full-width and ideographic dots as ordinary ones.
    text = unicodedata.normalize("NFKC", body).replace("\u3002", ".").lower()
    hosts = [*_HOST.findall(text), *_IPV4.findall(text), *_LINK.findall(text)]
    return all(
        any(host == domain or host.endswith(f".{domain}") for domain in allowed_domains)
        for host in hosts
    )
