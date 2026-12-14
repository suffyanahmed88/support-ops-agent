"""The contract between the agent runtime and a language model.

A request is rebuilt from the database for every turn, so providers keep no state
between calls. Its parts are ordered from most to least stable (system prompt, tools,
conversation), which is what provider-side prompt caching needs.
"""

from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar, Protocol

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
    # What the provider returned as ``ModelResponse.state`` for this turn.
    state: JsonObject | None = None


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
    REFUSED = "refused"


@dataclass(frozen=True)
class Usage:
    """Tokens of one call. ``input_tokens`` counts everything sent, cached or not."""

    input_tokens: int
    output_tokens: int
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


@dataclass(frozen=True)
class ModelResponse:
    text: str
    usage: Usage
    tool_calls: tuple[ModelToolCall, ...] = field(default=())
    finish_reason: FinishReason = FinishReason.COMPLETE
    # None when the price of the model is not known.
    cost_usd: Decimal | None = None
    # Opaque to the runtime, which stores it and hands it back with the turn.
    state: JsonObject | None = None


class ModelError(Exception):
    """A call that produced no turn. The message must be safe to log."""

    reason: ClassVar[str]


class ModelUnavailableError(ModelError):
    """A temporary failure, such as rate limiting or an outage. The runtime retries it."""

    reason = "model_unavailable"

    def __init__(self, message: str = "", *, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class ModelProtocolError(ModelUnavailableError):
    """The answer did not have the documented shape. A repeated call may well be fine."""

    reason = "model_response_invalid"


class ModelRejectedError(ModelError):
    """The provider rejected the request, and repeating it would not help."""

    reason = "model_rejected_request"


class ModelAccessError(ModelRejectedError):
    """The credentials, the account or its permissions are the problem."""

    reason = "model_access_denied"


class ModelProvider(Protocol):
    @property
    def name(self) -> str:
        """Identifies the service and the model, for example ``anthropic/claude-opus-5-5``."""
        ...

    async def generate(self, request: ModelRequest) -> ModelResponse:
        """Produce the next turn. The runtime enforces the timeout by cancelling this call."""
        ...

    async def close(self) -> None: ...
