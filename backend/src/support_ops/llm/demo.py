"""Scripts for the local demo. They stand in for a model until real providers exist."""

from support_ops.llm.scripted import ScriptedProvider, call, say

# Any ticket without a script of its own is looked at and handed to a person.
FALLBACK = [
    call(("get_customer", {}), ("list_orders", {})),
    call(
        (
            "escalate",
            {"team": "general", "summary": "The demo provider has no script for this ticket."},
        )
    ),
    say("Looked up the customer and their orders, then escalated the ticket."),
]


def demo_provider() -> ScriptedProvider:
    return ScriptedProvider([], FALLBACK)
