"""Both HTTP adapters against a local server that speaks their protocol.

No test calls a real model API. The answers follow the public API references.
"""

import json
import logging
import subprocess
import sys
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager, redirect_stdout
from decimal import Decimal
from io import StringIO
from typing import Any, ClassVar

import pytest
from pydantic import SecretStr

from support_ops.agent.states import CallStatus, RunStatus
from support_ops.agent.tools import default_tools
from support_ops.config import Settings
from support_ops.db.models import RunStep, TicketReply, TicketStatus
from support_ops.llm.base import (
    AssistantMessage,
    FinishReason,
    ModelAccessError,
    ModelProtocolError,
    ModelProvider,
    ModelRejectedError,
    ModelRequest,
    ModelResponse,
    ModelToolCall,
    ModelUnavailableError,
    ToolResultMessage,
    Usage,
    UserMessage,
)
from support_ops.llm.factory import ProviderNotConfiguredError, build_provider, provider_name
from support_ops.llm.pricing import ANTHROPIC_PRICES, Price
from support_ops.logging import configure_logging

from .fake_model_server import Answer, FakeModelServer, fake_model_server
from .harness import Harness

KEY = "sk-test-never-log-this"
REQUEST = ModelRequest(
    system="Be helpful.",
    tools=default_tools().specs,
    messages=(UserMessage("Handle this."),),
    max_output_tokens=500,
)


class Anthropic:
    """Writes answers the way the Messages API does."""

    path = "/v1/messages"
    settings: ClassVar[dict[str, str]] = {
        "model_provider": "anthropic",
        "model_name": "claude-opus-5-5",
    }
    refusal_reason = "refusal"
    cut_off_reason = "max_tokens"

    @staticmethod
    def turn(text: str = "", *calls: tuple[str, Any], stop: str | None = None) -> dict[str, Any]:
        content: list[dict[str, Any]] = [
            {"type": "thinking", "thinking": "", "signature": f"signed {text}"}
        ]
        if text:
            content.append({"type": "text", "text": text})
        content.extend(
            {"type": "tool_use", "id": f"toolu_{i}", "name": name, "input": arguments}
            for i, (name, arguments) in enumerate(calls)
        )
        return {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": "claude-opus-5-5",
            "content": content,
            "stop_reason": stop or ("tool_use" if calls else "end_turn"),
            "usage": {
                "input_tokens": 100,
                "cache_creation_input_tokens": 200,
                "cache_read_input_tokens": 700,
                "output_tokens": 50,
            },
        }


class OpenAI:
    """Writes answers the way Chat Completions does."""

    path = "/v1/chat/completions"
    settings: ClassVar[dict[str, str]] = {
        "model_provider": "openai_compatible",
        "model_name": "some-model",
    }
    refusal_reason = "content_filter"
    cut_off_reason = "length"

    @staticmethod
    def turn(text: str = "", *calls: tuple[str, Any], stop: str | None = None) -> dict[str, Any]:
        message: dict[str, Any] = {"role": "assistant", "content": text or None, "refusal": None}
        if calls:
            message["tool_calls"] = [
                {
                    "id": f"call_{i}",
                    "type": "function",
                    "function": {
                        "name": name,
                        "arguments": arguments
                        if isinstance(arguments, str)
                        else json.dumps(arguments),
                    },
                }
                for i, (name, arguments) in enumerate(calls)
            ]
        finish_reason = stop or ("tool_calls" if calls else "stop")
        return {
            "id": "chatcmpl-1",
            "object": "chat.completion",
            "model": "some-model",
            "choices": [{"index": 0, "finish_reason": finish_reason, "message": message}],
            "usage": {
                "prompt_tokens": 1_000,
                "completion_tokens": 50,
                "total_tokens": 1_050,
                "prompt_tokens_details": {"cached_tokens": 700, "cache_write_tokens": 200},
            },
        }


type Dialect = type[Anthropic] | type[OpenAI]


@pytest.fixture
def server() -> Iterator[FakeModelServer]:
    with fake_model_server() as fake:
        yield fake


@pytest.fixture(params=[Anthropic, OpenAI], ids=["anthropic", "openai_compatible"])
def dialect(request: pytest.FixtureRequest) -> Dialect:
    chosen: Dialect = request.param
    return chosen


def configure(settings: Settings, dialect: Dialect, server: FakeModelServer) -> Settings:
    return settings.model_copy(
        update={
            **dialect.settings,
            "anthropic_api_key": SecretStr(KEY),
            "openai_api_key": SecretStr(KEY),
            "anthropic_base_url": server.url,
            "openai_base_url": f"{server.url}/v1",
        }
    )


@pytest.fixture
async def provider(
    settings: Settings, dialect: Dialect, server: FakeModelServer
) -> AsyncIterator[ModelProvider]:
    built = build_provider(configure(settings, dialect, server))
    yield built
    await built.close()


async def test_a_turn_is_sent_and_read(
    provider: ModelProvider, dialect: Dialect, server: FakeModelServer
) -> None:
    calls: list[tuple[str, Any]] = [("get_customer", {}), ("list_orders", {})]
    server.queue(dialect.turn("Looking.", *calls))

    response = await provider.generate(REQUEST)

    assert response.text == "Looking."
    assert [(call.name, call.arguments) for call in response.tool_calls] == calls
    assert response.finish_reason is FinishReason.COMPLETE
    assert response.usage == Usage(
        input_tokens=1_000, output_tokens=50, cache_read_tokens=700, cache_write_tokens=200
    )
    [sent] = server.received
    assert (sent.path, sent.headers["authorization"]) == (dialect.path, f"Bearer {KEY}")
    assert len(sent.body["tools"]) == len(REQUEST.tools)
    assert 500 in (sent.body.get("max_tokens"), sent.body.get("max_completion_tokens"))


async def test_the_whole_conversation_is_sent_in_the_shape_the_api_accepts(
    provider: ModelProvider, dialect: Dialect, server: FakeModelServer
) -> None:
    calls = (
        ModelToolCall("a", "get_customer", {}),
        ModelToolCall("b", "look up; everything!", "{not json"),
    )
    server.queue(dialect.turn("Done."))
    history = (
        UserMessage("Handle this."),
        AssistantMessage("", calls),
        ToolResultMessage("a", "{}", is_error=False),
        ToolResultMessage("b", '{"error":"Invalid call."}', is_error=True),
    )
    await provider.generate(ModelRequest("Be helpful.", REQUEST.tools, history, 500))

    messages = server.received[0].body["messages"]
    name, arguments = "look_up__everything_", {"invalid_arguments": "{not json"}
    if dialect is Anthropic:
        # Both results in one message, and no empty text block.
        assert [message["role"] for message in messages] == ["user", "assistant", "user"]
        assert [block["type"] for block in messages[1]["content"]] == ["tool_use", "tool_use"]
        assert (
            messages[1]["content"][1] | {"name": name, "input": arguments}
            == (messages[1]["content"][1])
        )
        assert [block["is_error"] for block in messages[2]["content"]] == [False, True]
    else:
        assert [message["role"] for message in messages] == [
            "system",
            "user",
            "assistant",
            "tool",
            "tool",
        ]
        function = messages[2]["tool_calls"][1]["function"]
        assert (function["name"], json.loads(function["arguments"])) == (name, arguments)


@pytest.mark.parametrize(
    ("status", "headers", "expected"),
    [
        (400, {}, ModelRejectedError),
        (401, {}, ModelAccessError),
        (403, {}, ModelAccessError),
        (404, {}, ModelRejectedError),
        (429, {"retry-after": "7"}, ModelUnavailableError),
        (500, {}, ModelUnavailableError),
        (500, {"x-should-retry": "false"}, ModelRejectedError),
        (529, {}, ModelUnavailableError),
    ],
)
async def test_http_errors_are_sorted_into_types(
    provider: ModelProvider,
    server: FakeModelServer,
    status: int,
    headers: dict[str, str],
    expected: type[Exception],
) -> None:
    body = {"error": {"type": "some_error", "message": "you sent: card 4111 1111"}}
    server.queue(Answer(body, status, headers))

    with pytest.raises(expected) as raised:
        await provider.generate(REQUEST)

    assert type(raised.value) is expected
    assert str(status) in str(raised.value)
    assert "4111" not in str(raised.value)
    if isinstance(raised.value, ModelUnavailableError):
        assert raised.value.retry_after == (7 if headers else None)
    # The runtime does the retrying, so the library must not.
    assert len(server.received) == 1


async def test_a_slow_or_unreachable_server_counts_as_unavailable(
    settings: Settings, dialect: Dialect
) -> None:
    with fake_model_server() as server:
        hasty = configure(settings, dialect, server).model_copy(
            update={"model_timeout_seconds": 0.1}
        )
        provider = build_provider(hasty)
        server.queue(Answer(dialect.turn("Late."), delay_seconds=0.4))
        with pytest.raises(ModelUnavailableError, match="Timeout"):
            await provider.generate(REQUEST)
    with pytest.raises(ModelUnavailableError):
        await provider.generate(REQUEST)
    await provider.close()


def without(answer: dict[str, Any], key: str) -> dict[str, Any]:
    return {name: value for name, value in answer.items() if name != key}


@pytest.mark.parametrize(
    "damage",
    [
        lambda answer: "<html>Bad gateway</html>",
        lambda answer: "[]",
        lambda answer: "",
        lambda answer: json.dumps(answer)[:-20],
        lambda answer: without(answer, "usage"),
        lambda answer: without(without(answer, "choices"), "content"),
        lambda answer: json.dumps(answer).replace("50", "-50"),
        lambda answer: json.dumps(answer).replace("50", "1e999"),
        lambda answer: "[" * 100_000 + "]" * 100_000,
    ],
    ids=[
        "html",
        "wrong_type",
        "empty",
        "cut_short",
        "no_usage",
        "no_content",
        "negative_usage",
        "infinity",
        "nested",
    ],
)
async def test_a_malformed_answer_is_a_typed_error(
    provider: ModelProvider, dialect: Dialect, server: FakeModelServer, damage: Any
) -> None:
    server.queue(Answer(damage(dialect.turn("Hello."))))

    with pytest.raises(ModelProtocolError):
        await provider.generate(REQUEST)


@pytest.mark.parametrize("reason", ["pause_turn", "something_new", "tool_use", "tool_calls"])
async def test_a_stop_reason_that_makes_no_sense_is_refused(
    provider: ModelProvider, dialect: Dialect, server: FakeModelServer, reason: str
) -> None:
    server.queue(dialect.turn("Hello.", stop=reason))

    with pytest.raises(ModelProtocolError):
        await provider.generate(REQUEST)


async def test_refused_and_cut_off_turns_still_report_their_usage(
    provider: ModelProvider, dialect: Dialect, server: FakeModelServer
) -> None:
    reply = ("send_reply", {"body": "Hello"})
    server.queue(
        dialect.turn("Partial", reply, stop=dialect.refusal_reason),
        dialect.turn("Partial", reply, stop=dialect.cut_off_reason),
    )

    refused = await provider.generate(REQUEST)
    cut_off = await provider.generate(REQUEST)

    assert (refused.finish_reason, refused.text, refused.tool_calls) == (
        FinishReason.REFUSED,
        "",
        (),
    )
    assert cut_off.finish_reason is FinishReason.TRUNCATED
    assert refused.usage == cut_off.usage == Usage(1_000, 50, 700, 200)


async def test_openai_refusals_and_unusual_calls(
    settings: Settings, server: FakeModelServer
) -> None:
    provider = build_provider(configure(settings, OpenAI, server))
    refusal, custom = OpenAI.turn("x"), OpenAI.turn("", ("a", "{}"), ("b", '{"amount": NaN}'))
    refusal["choices"][0]["message"] = {"content": None, "refusal": "I can't help with that."}
    custom["choices"][0]["message"]["tool_calls"][0] = {
        "id": "call_0",
        "type": "custom",
        "custom": {"name": "a", "input": "x"},
    }
    server.queue(refusal, custom)

    assert (await provider.generate(REQUEST)).finish_reason is FinishReason.REFUSED
    calls = (await provider.generate(REQUEST)).tool_calls
    assert [call.name for call in calls] == ["unsupported_call", "b"]
    assert calls[1].arguments == '{"amount": NaN}'
    await provider.close()


# Anthropic's signed thinking


def answered(state: ModelResponse, result: str) -> tuple[AssistantMessage, ToolResultMessage]:
    call = ModelToolCall("our-id", "get_customer", {})
    return (
        AssistantMessage(state.text, (call,), state.state),
        ToolResultMessage("our-id", result, is_error=False),
    )


async def test_thinking_goes_back_only_while_its_history_is_unchanged(
    settings: Settings, server: FakeModelServer
) -> None:
    provider = build_provider(configure(settings, Anthropic, server))

    async def ask(*history: AssistantMessage | ToolResultMessage) -> ModelResponse:
        server.queue(Anthropic.turn("Turn", ("get_customer", {})))
        messages = (UserMessage("Handle this."), *history)
        return await provider.generate(ModelRequest("Be helpful.", REQUEST.tools, messages, 500))

    def thinking_sent() -> list[bool]:
        return [
            any(block["type"] == "thinking" for block in message["content"])
            for message in server.received[-1].body["messages"]
            if message["role"] == "assistant"
        ]

    first = answered(await ask(), "one")
    second = answered(await ask(*first), "two")
    await ask(*first, *second)
    assert thinking_sent() == [True, True]
    sent = server.received[-1].body["messages"]
    assert sent[1]["content"] == Anthropic.turn("Turn", ("get_customer", {}))["content"]
    assert sent[2]["content"][0]["tool_use_id"] == "toolu_0"

    # The first result is dropped to save space. Only the turn before it is still intact.
    shortened = (first[0], ToolResultMessage("our-id", "removed", is_error=False))
    third = answered(await ask(*shortened, *second), "three")
    assert thinking_sent() == [True, False]
    # The turn that was written after the cut is tied to the shortened history.
    await ask(*shortened, *second, *third)
    assert thinking_sent() == [True, False, True]

    # Another model cannot use it at all.
    other = build_provider(
        configure(settings, Anthropic, server).model_copy(
            update={"model_name": "claude-sonnet-5-5"}
        )
    )
    server.queue(Anthropic.turn("Turn"))
    await other.generate(
        ModelRequest("Be helpful.", REQUEST.tools, (UserMessage("Handle this."), *first), 500)
    )
    assert thinking_sent() == [False]
    await provider.close()
    await other.close()


# Whole runs


async def test_a_run_driven_over_http(
    harness: Harness, settings: Settings, dialect: Dialect, server: FakeModelServer
) -> None:
    provider = build_provider(
        configure(settings, dialect, server).model_copy(
            update={"model_price": Price(input=Decimal(4), output=Decimal(20))}
        )
    )
    server.queue(
        dialect.turn("Looking.", ("get_customer", {}), ("drop_tables", {})),
        dialect.turn("", ("send_reply", {"text": "wrong field"})),
        dialect.turn("", ("send_reply", {"body": "We are on it."})),
        dialect.turn("Replied."),
    )
    run_id = await harness.start()
    await harness.worker(provider).run_until_idle()
    await provider.close()

    run = await harness.run(run_id)
    assert (run.status, run.summary) == (RunStatus.COMPLETED, "Replied.")
    assert [call.status for call in await harness.calls(run_id)] == [
        CallStatus.SUCCEEDED,
        CallStatus.INVALID,
        CallStatus.INVALID,
        CallStatus.SUCCEEDED,
    ]
    assert [reply.body for reply in await harness.all(TicketReply)] == ["We are on it."]
    assert run.cost_usd == 4 * Decimal("0.005")
    steps = await harness.all(RunStep)
    assert {step.provider for step in steps} == {provider.name}
    assert {(step.cache_read_tokens, step.cache_write_tokens) for step in steps} == {(700, 200)}


async def test_failures_over_http_end_in_a_known_state(
    harness: Harness, settings: Settings, dialect: Dialect, server: FakeModelServer
) -> None:
    provider = build_provider(configure(settings, dialect, server))
    server.queue(
        # A rate limit and one garbled answer are survived.
        Answer({}, status=429),
        Answer("garbage"),
        dialect.turn("Fine."),
        Answer({}, status=401),
        dialect.turn("", ("send_reply", {"body": "Hi"}), stop=dialect.refusal_reason),
        *[Answer("garbage")] * 5,
    )
    reasons = []
    for _ in range(4):
        run_id = await harness.start()
        await harness.worker(provider).run_until_idle()
        run = await harness.run(run_id)
        reasons.append(run.stop_reason)
        assert (await harness.ticket(run)).status is TicketStatus.NEEDS_HUMAN
    await provider.close()

    assert reasons == [None, "model_access_denied", "model_refused", "model_response_invalid"]
    assert await harness.all(TicketReply) == []


async def test_a_requested_pause_delays_the_retry(
    harness: Harness, settings: Settings, dialect: Dialect, server: FakeModelServer
) -> None:
    provider = build_provider(configure(settings, dialect, server))
    server.queue(Answer({}, 429, {"retry-after": "120"}))
    run_id = await harness.start()
    await harness.worker(provider).run_until_idle()
    await provider.close()

    run = await harness.run(run_id)
    assert run.status is RunStatus.QUEUED
    assert 110 < (run.available_at - run.created_at).total_seconds() < 180


@contextmanager
def app_logging() -> Iterator[StringIO]:
    """What the application's own logging set-up writes, at its most talkative."""
    root = logging.getLogger()
    handlers, level = root.handlers, root.level
    output = StringIO()
    with redirect_stdout(output):
        configure_logging("DEBUG")
    try:
        yield output
    finally:
        root.handlers = handlers
        root.setLevel(level)


async def test_keys_and_customer_text_stay_out_of_the_logs(
    harness: Harness,
    settings: Settings,
    dialect: Dialect,
    server: FakeModelServer,
) -> None:
    ticket = "My card number is 4111-PRIVATE-TICKET"
    provider = build_provider(configure(settings, dialect, server))
    server.queue(
        dialect.turn("", ("send_reply", {"body": "PRIVATE-REPLY"})),
        dialect.turn("PRIVATE-SUMMARY"),
        # Providers quote the request in their errors.
        Answer({"error": {"message": f"{KEY} {ticket}"}}, status=400),
        Answer(f"garbage {ticket}"),
        Answer({}, status=401),
    )
    with app_logging() as output:
        for _ in range(3):
            await harness.start(body=ticket)
            await harness.worker(provider).run_until_idle()
    await provider.close()

    assert len(server.received) == 5
    assert ticket in json.dumps(server.received[0].body)
    logged = output.getvalue()
    assert "model.rejected" in logged  # so the capture works
    assert KEY not in logged
    assert "PRIVATE" not in logged
    assert KEY not in repr(provider)


# Configuration and prices


def test_a_provider_without_its_settings_is_refused(settings: Settings) -> None:
    anthropic = settings.model_copy(update={"model_provider": "anthropic"})
    openai = settings.model_copy(
        update={"model_provider": "openai_compatible", "openai_api_key": SecretStr(KEY)}
    )

    with pytest.raises(ProviderNotConfiguredError, match="SUPPORTOPS_ANTHROPIC_API_KEY"):
        build_provider(anthropic)
    with pytest.raises(ProviderNotConfiguredError, match="SUPPORTOPS_MODEL_NAME"):
        build_provider(openai)
    # The API needs only the name, so it can run without the key.
    assert provider_name(anthropic) == "anthropic/claude-opus-5-5"
    assert provider_name(settings) == build_provider(settings).name


def test_an_unused_sdk_is_not_loaded() -> None:
    script = (
        "import sys, support_ops.main; print({'anthropic', 'openai'}.intersection(sys.modules))"
    )
    loaded = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert loaded.stdout.strip() == "set()"


def test_costs_follow_the_price_list() -> None:
    usage = Usage(1_000, 50, cache_read_tokens=700, cache_write_tokens=200)

    # 100 x 4 + 700 x 0.20 + 200 x 5 + 50 x 20, per million
    assert ANTHROPIC_PRICES["claude-opus-5-5"].cost(usage) == Decimal("0.00254")
    assert Price(input=Decimal(1), output=Decimal(2)).cost(usage) == Decimal("0.0011")
    assert ANTHROPIC_PRICES["claude-haiku-5-5"].cost(Usage(100_001, 1)) is None
