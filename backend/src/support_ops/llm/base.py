"""The contract between the agent runtime and a language model.

A request is rebuilt from the database for every turn, so providers keep no state
between calls. Its parts are ordered from most to least stable (system prompt, tools,
conversation), which is what provider-side prompt caching needs.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol

from support_ops.db.base import JsonObject


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: JsonObject


@dataclass(frozen=True)
class ModelToolCall:
    """A tool call as the model wrote it. Nothing about it has been validated."""

    id: str
    name: str
    arguments: Any


@dataclass(frozen=True)
class UserMessage:
    text: str


@dataclass(frozen=True)
class AssistantMessage:
    text: str
    tool_calls: tuple[ModelToolCall, ...]


@dataclass(frozen=True)
class ToolResultMessage:
    call_id: str
    content: str
    is_error: bool


type Message = UserMessage | AssistantMessage | ToolResultMessage


@dataclass(frozen=True)
class ModelRequest:
    system: str
    tools: tuple[ToolSpec, ...]
    messages: tuple[Message, ...]
    max_output_tokens: int


class FinishReason(StrEnum):
    COMPLETE = "complete"
    TRUNCATED = "truncated"


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class ModelResponse:
    text: str
    usage: Usage
    tool_calls: tuple[ModelToolCall, ...] = field(default=())
    finish_reason: FinishReason = FinishReason.COMPLETE


class ModelUnavailableError(Exception):
    """A temporary failure, such as rate limiting or an outage. The runtime retries it."""


class ModelRejectedError(Exception):
    """The provider refused the request, and repeating it would not help."""


class ModelProvider(Protocol):
    @property
    def name(self) -> str: ...

    async def generate(self, request: ModelRequest) -> ModelResponse:
        """Produce the next turn. The runtime enforces the timeout by cancelling this call."""
        ...
