"""The Anthropic Messages API."""

import hashlib
import json
from collections.abc import Sequence
from typing import Annotated, Any, Literal, cast

from anthropic import APIConnectionError, APIError, APIStatusError, AsyncAnthropic, Timeout
from anthropic.types import MessageParam, ToolParam
from pydantic import BaseModel, Discriminator, Tag

from support_ops.db.base import JsonObject
from support_ops.llm.base import (
    AssistantMessage,
    FinishReason,
    ModelProtocolError,
    ModelRequest,
    ModelResponse,
    ModelToolCall,
    ModelUnavailableError,
    ToolResultMessage,
    Usage,
    UserMessage,
)
from support_ops.llm.pricing import Price
from support_ops.llm.wire import (
    TokenCount,
    failure_for_status,
    read_answer,
    sendable_arguments,
    sendable_name,
)

CONNECT_TIMEOUT_SECONDS = 5.0

type Effort = Literal["low", "medium", "high", "xhigh", "max"]

FINISH_REASONS = {
    "end_turn": FinishReason.COMPLETE,
    "stop_sequence": FinishReason.COMPLETE,
    "tool_use": FinishReason.COMPLETE,
    "max_tokens": FinishReason.TRUNCATED,
    "model_context_window_exceeded": FinishReason.TRUNCATED,
    "refusal": FinishReason.REFUSED,
}


class _Text(BaseModel):
    text: str


class _ToolUse(BaseModel):
    id: str
    name: str
    input: dict[str, Any]


class _Other(BaseModel):
    """Thinking, and kinds of block that do not exist yet."""

    type: str


def _block_kind(block: Any) -> str:
    kind = block.get("type") if isinstance(block, dict) else None
    return kind if kind in {"text", "tool_use"} else "other"


_Block = Annotated[
    Annotated[_Text, Tag("text")]
    | Annotated[_ToolUse, Tag("tool_use")]
    | Annotated[_Other, Tag("other")],
    Discriminator(_block_kind),
]


class _Usage(BaseModel):
    input_tokens: TokenCount
    output_tokens: TokenCount
    cache_creation_input_tokens: TokenCount | None = None
    cache_read_input_tokens: TokenCount | None = None


class _Answer(BaseModel):
    content: list[_Block]
    stop_reason: str
    usage: _Usage


class AnthropicProvider:
    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        effort: Effort,
        timeout_seconds: float,
        price: Price | None,
    ) -> None:
        self.name = self.name_for(model)
        self._model = model
        self._effort = effort
        self._price = price
        self._client = AsyncAnthropic(
            api_key=api_key,
            base_url=base_url,
            timeout=Timeout(timeout_seconds, connect=CONNECT_TIMEOUT_SECONDS),
            # The runtime retries. It survives a restart and does not hold a worker meanwhile.
            max_retries=0,
        )

    @staticmethod
    def name_for(model: str) -> str:
        return f"anthropic/{model}"

    async def close(self) -> None:
        await self._client.close()

    async def generate(self, request: ModelRequest) -> ModelResponse:
        messages, prefix = self._render(request)
        try:
            answer = await self._client.messages.with_raw_response.create(
                model=self._model,
                max_tokens=request.max_output_tokens,
                system=request.system,
                tools=[
                    ToolParam(
                        name=tool.name,
                        description=tool.description,
                        input_schema=tool.input_schema,
                    )
                    for tool in request.tools
                ],
                messages=messages,
                output_config={"effort": self._effort},
                cache_control={"type": "ephemeral"},
            )
            body = await answer.text()
        except APIStatusError as error:
            raise failure_for_status(
                error.status_code, error.response.headers, error.request_id
            ) from None
        except APIConnectionError as error:
            raise ModelUnavailableError(type(error).__name__) from None
        except APIError as error:
            raise ModelProtocolError(type(error).__name__) from None
        return self._read(body, prefix)

    def _read(self, body: str, prefix: str) -> ModelResponse:
        answer, raw = read_answer(_Answer, body)
        finish_reason = FINISH_REASONS.get(answer.stop_reason)
        calls = tuple(
            ModelToolCall(id=block.id, name=block.name, arguments=block.input)
            for block in answer.content
            if isinstance(block, _ToolUse)
        )
        if finish_reason is None or (answer.stop_reason == "tool_use" and not calls):
            raise ModelProtocolError("unexpected stop reason")
        cache_read = answer.usage.cache_read_input_tokens or 0
        cache_write = answer.usage.cache_creation_input_tokens or 0
        usage = Usage(
            # The API reports these three separately.
            input_tokens=answer.usage.input_tokens + cache_read + cache_write,
            output_tokens=answer.usage.output_tokens,
            cache_read_tokens=cache_read,
            cache_write_tokens=cache_write,
        )
        cost = self._price.cost(usage) if self._price else None
        if finish_reason is FinishReason.REFUSED:
            # A refusal can arrive after some output, which must not be used.
            return ModelResponse("", usage, finish_reason=finish_reason, cost_usd=cost)
        return ModelResponse(
            text="".join(block.text for block in answer.content if isinstance(block, _Text)),
            usage=usage,
            tool_calls=calls,
            finish_reason=finish_reason,
            cost_usd=cost,
            state={"model": self._model, "prefix": prefix, "content": raw["content"]},
        )

    def _render(self, request: ModelRequest) -> tuple[list[MessageParam], str]:
        """The messages to send, and a fingerprint of everything in the request.

        A turn goes back exactly as the model wrote it, including its signed thinking. The
        API ties that thinking to the model and to all that came before it, so this only
        works while nothing before the turn has changed. The runtime does change it, for
        instance when it drops old tool results to save space. The turn is then rebuilt
        from its text and tool calls, which is always accepted.
        """
        fingerprint = hashlib.sha256(
            _canonical(
                [request.system, [[t.name, t.description, t.input_schema] for t in request.tools]]
            )
        )
        messages: list[JsonObject] = []
        call_ids: dict[str, str] = {}
        for message in request.messages:
            match message:
                case UserMessage(text):
                    messages.append({"role": "user", "content": text})
                    fingerprint.update(_canonical(["user", text]))
                case AssistantMessage(text, calls, state):
                    content = self._replay(state, fingerprint.hexdigest())
                    if content is None:
                        content = _rebuild(text, calls)
                    messages.append({"role": "assistant", "content": content})
                    used = [block["id"] for block in content if block["type"] == "tool_use"]
                    call_ids |= zip((call.id for call in calls), used, strict=True)
                    fingerprint.update(
                        _canonical(["assistant", text, [[c.name, c.arguments] for c in calls]])
                    )
                case ToolResultMessage(call_id, text, is_error):
                    result = {
                        "type": "tool_result",
                        "tool_use_id": call_ids[call_id],
                        "content": text,
                        "is_error": is_error,
                    }
                    # All results of a turn belong in one message.
                    if isinstance(messages[-1]["content"], list) and messages[-1]["role"] == "user":
                        messages[-1]["content"].append(result)
                    else:
                        messages.append({"role": "user", "content": [result]})
                    fingerprint.update(_canonical(["result", text, is_error]))
        return cast(list[MessageParam], messages), fingerprint.hexdigest()

    def _replay(self, state: JsonObject | None, prefix: str) -> list[JsonObject] | None:
        if state is None or state.get("model") != self._model or state.get("prefix") != prefix:
            return None
        content: list[JsonObject] = state["content"]
        return content


def _rebuild(text: str, calls: Sequence[ModelToolCall]) -> list[JsonObject]:
    content: list[JsonObject] = [{"type": "text", "text": text}] if text.strip() else []
    content.extend(
        {
            "type": "tool_use",
            "id": call.id,
            "name": sendable_name(call.name),
            "input": sendable_arguments(call.arguments),
        }
        for call in calls
    )
    return content


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True).encode()
