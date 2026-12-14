"""A deterministic provider that plays back scripts, for tests and the local demo.

It is not a model: it ignores what a ticket means. The next turn depends only on the
request, so a run that resumes in another process continues at the right place.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from support_ops.llm.base import (
    AssistantMessage,
    ModelRequest,
    ModelResponse,
    ModelToolCall,
    Usage,
    UserMessage,
)

SIMULATED_USAGE = Usage(input_tokens=400, output_tokens=60)

type Turn = ModelResponse | Callable[[ModelRequest], ModelResponse]


@dataclass(frozen=True)
class Script:
    """Turns to play when ``trigger`` occurs in the first user message."""

    trigger: str
    turns: Sequence[Turn]


def say(text: str, *, usage: Usage = SIMULATED_USAGE) -> ModelResponse:
    return ModelResponse(text=text, usage=usage, cost_usd=Decimal(0))


def call(*calls: tuple[str, Any], text: str = "", usage: Usage = SIMULATED_USAGE) -> ModelResponse:
    """A turn that calls tools. The runtime does not rely on call ids being unique."""
    tool_calls = tuple(
        ModelToolCall(id=f"call_{index}", name=name, arguments=arguments)
        for index, (name, arguments) in enumerate(calls)
    )
    return ModelResponse(text=text, usage=usage, tool_calls=tool_calls, cost_usd=Decimal(0))


class ScriptedProvider:
    name = "scripted"

    def __init__(self, scripts: Sequence[Script], fallback: Sequence[Turn]) -> None:
        self._scripts = scripts
        self._fallback = fallback

    async def generate(self, request: ModelRequest) -> ModelResponse:
        opening = next(
            (message.text for message in request.messages if isinstance(message, UserMessage)), ""
        )
        turns = next(
            (script.turns for script in self._scripts if script.trigger in opening), self._fallback
        )
        position = sum(isinstance(message, AssistantMessage) for message in request.messages)
        if position >= len(turns):
            return say("The script has ended.")
        turn = turns[position]
        return turn(request) if callable(turn) else turn

    async def close(self) -> None:
        pass
