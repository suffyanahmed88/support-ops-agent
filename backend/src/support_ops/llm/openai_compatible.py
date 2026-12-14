"""Chat Completions, as defined by OpenAI and offered by many other servers."""

import json
from typing import Any, cast

from openai import APIConnectionError, APIError, APIStatusError, AsyncOpenAI, Timeout
from openai.types.chat import ChatCompletionMessageParam, ChatCompletionToolParam
from pydantic import BaseModel, Field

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
    parse_json,
    read_answer,
    sendable_arguments,
    sendable_name,
)

CONNECT_TIMEOUT_SECONDS = 5.0

FINISH_REASONS = {
    "stop": FinishReason.COMPLETE,
    "tool_calls": FinishReason.COMPLETE,
    "length": FinishReason.TRUNCATED,
    "content_filter": FinishReason.REFUSED,
}


class _Function(BaseModel):
    name: str
    arguments: str


class _ToolCall(BaseModel):
    id: str = ""
    # Missing for kinds of call other than functions.
    function: _Function | None = None


class _Message(BaseModel):
    content: str | None = None
    refusal: str | None = None
    tool_calls: list[_ToolCall] | None = None


class _Choice(BaseModel):
    finish_reason: str
    message: _Message


class _PromptDetails(BaseModel):
    cached_tokens: TokenCount | None = None
    cache_write_tokens: TokenCount | None = None


class _Usage(BaseModel):
    prompt_tokens: TokenCount
    completion_tokens: TokenCount
    prompt_tokens_details: _PromptDetails | None = None


class _Answer(BaseModel):
    choices: list[_Choice] = Field(min_length=1)
    # Without it a run could not be held to its budget.
    usage: _Usage


class OpenAICompatibleProvider:
    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        timeout_seconds: float,
        price: Price | None,
    ) -> None:
        self.name = self.name_for(model)
        self._model = model
        self._price = price
        self._client = AsyncOpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=Timeout(timeout_seconds, connect=CONNECT_TIMEOUT_SECONDS),
            # The runtime retries. It survives a restart and does not hold a worker meanwhile.
            max_retries=0,
        )

    @staticmethod
    def name_for(model: str) -> str:
        return f"openai-compatible/{model}"

    async def close(self) -> None:
        await self._client.close()

    async def generate(self, request: ModelRequest) -> ModelResponse:
        try:
            answer = await self._client.chat.completions.with_raw_response.create(
                model=self._model,
                max_completion_tokens=request.max_output_tokens,
                messages=_render(request),
                tools=[
                    ChatCompletionToolParam(
                        type="function",
                        function={
                            "name": tool.name,
                            "description": tool.description,
                            "parameters": tool.input_schema,
                        },
                    )
                    for tool in request.tools
                ],
            )
            body = answer.text
        except APIStatusError as error:
            raise failure_for_status(
                error.status_code, error.response.headers, error.request_id
            ) from None
        except APIConnectionError as error:
            raise ModelUnavailableError(type(error).__name__) from None
        except APIError as error:
            raise ModelProtocolError(type(error).__name__) from None
        return self._read(body)

    def _read(self, body: str) -> ModelResponse:
        answer, _ = read_answer(_Answer, body)
        choice = answer.choices[0]
        message = choice.message
        finish_reason = FINISH_REASONS.get(choice.finish_reason)
        if finish_reason is None or (
            choice.finish_reason == "tool_calls" and not message.tool_calls
        ):
            raise ModelProtocolError("unexpected finish reason")
        details = answer.usage.prompt_tokens_details or _PromptDetails()
        usage = Usage(
            # Here the total already includes cached tokens.
            input_tokens=answer.usage.prompt_tokens,
            output_tokens=answer.usage.completion_tokens,
            cache_read_tokens=details.cached_tokens or 0,
            cache_write_tokens=details.cache_write_tokens or 0,
        )
        cost = self._price.cost(usage) if self._price else None
        if message.refusal or finish_reason is FinishReason.REFUSED:
            return ModelResponse("", usage, finish_reason=FinishReason.REFUSED, cost_usd=cost)
        return ModelResponse(
            text=message.content or "",
            usage=usage,
            tool_calls=tuple(map(_read_call, message.tool_calls or ())),
            finish_reason=finish_reason,
            cost_usd=cost,
        )


def _read_call(call: _ToolCall) -> ModelToolCall:
    if call.function is None:
        return ModelToolCall(id=call.id, name="unsupported_call", arguments=None)
    arguments: Any
    try:
        arguments = parse_json(call.function.arguments)
    except ValueError:
        # Passed on as text. The tool registry refuses it and tells the model why.
        arguments = call.function.arguments
    return ModelToolCall(id=call.id, name=call.function.name, arguments=arguments)


def _render(request: ModelRequest) -> list[ChatCompletionMessageParam]:
    messages: list[JsonObject] = [{"role": "system", "content": request.system}]
    for message in request.messages:
        match message:
            case UserMessage(text):
                messages.append({"role": "user", "content": text})
            case AssistantMessage(text, calls):
                rendered: JsonObject = {"role": "assistant", "content": text or None}
                if calls:
                    rendered["tool_calls"] = [
                        {
                            "id": call.id,
                            "type": "function",
                            "function": {
                                "name": sendable_name(call.name),
                                "arguments": json.dumps(sendable_arguments(call.arguments)),
                            },
                        }
                        for call in calls
                    ]
                messages.append(rendered)
            case ToolResultMessage(call_id, text):
                messages.append({"role": "tool", "tool_call_id": call_id, "content": text})
    return cast(list[ChatCompletionMessageParam], messages)
