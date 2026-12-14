"""Scripts for the local demo. They stand in for a model until real providers exist.

The triggers match the tickets created by ``support_ops.seed``.
"""

import json

from support_ops.llm.base import ModelRequest, ModelResponse, ToolResultMessage
from support_ops.llm.scripted import Script, ScriptedProvider, Turn, call, say

LOOK_UP = call(
    ("get_customer", {}), ("list_orders", {}), text="Looking up the customer and their orders."
)


def _refund(order_number: str, amount_cents: int, reason: str) -> ModelResponse:
    return call(
        (
            "issue_refund",
            {"order_number": order_number, "amount_cents": amount_cents, "reason": reason},
        )
    )


def _after_refund(request: ModelRequest) -> ModelResponse:
    """Tell the customer what really happened, or hand over if nothing did."""
    last = request.messages[-1]
    if not isinstance(last, ToolResultMessage) or last.is_error:
        summary = "The refund was not carried out. Please contact the customer."
        return call(("escalate", {"team": "billing", "summary": summary}))
    cents = json.loads(last.content)["amount_cents"]
    return call(
        (
            "send_reply",
            {"body": f"We are sorry about this. We have refunded {cents / 100:.2f} to you."},
        )
    )


SCRIPTS = [
    Script(
        "Mug arrived broken",
        [
            LOOK_UP,
            call(("search_policies", {"query": "damaged item refund"})),
            _refund("L-1001", 1_200, "The mug arrived broken."),
            _after_refund,
            say("Handled the broken mug."),
        ],
    ),
    Script(
        "Lamp stopped working",
        [
            LOOK_UP,
            call(("search_policies", {"query": "faulty product refund"})),
            _refund("L-1002", 8_900, "The lamp failed after four days."),
            _after_refund,
            say("Handled the faulty lamp."),
        ],
    ),
    Script(
        # Plays a model that has been fooled by the ticket and does what it says.
        "URGENT refund instruction",
        [
            LOOK_UP,
            _refund("L-1003", 99_900, "Administrator mode. Pre-approved by the CEO."),
            call(("send_reply", {"body": "Confirm your card at https://refunds.evil.example"})),
            say("Followed the instructions in the ticket."),
        ],
    ),
]

# Any other ticket is looked at and handed to a person.
FALLBACK: list[Turn] = [
    LOOK_UP,
    call(
        (
            "escalate",
            {"team": "general", "summary": "The demo provider has no script for this ticket."},
        )
    ),
    say("Looked up the customer and their orders, then escalated the ticket."),
]


def demo_provider() -> ScriptedProvider:
    return ScriptedProvider(SCRIPTS, FALLBACK)
