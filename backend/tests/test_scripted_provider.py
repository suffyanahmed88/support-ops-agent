from support_ops.llm.base import AssistantMessage, Message, ModelRequest, UserMessage
from support_ops.llm.scripted import Script, ScriptedProvider, call, say


def request(*messages: Message) -> ModelRequest:
    return ModelRequest(system="", tools=(), messages=messages, max_output_tokens=100)


async def test_the_next_turn_depends_only_on_the_conversation() -> None:
    provider = ScriptedProvider(
        [Script("mug", [call(("lookup", {})), lambda r: say(f"{len(r.messages)} messages")])],
        fallback=[say("fallback")],
    )
    opening = UserMessage("About my mug")
    answered = request(opening, AssistantMessage("", ()))

    assert (await provider.generate(request(opening))).tool_calls[0].name == "lookup"
    assert (await provider.generate(answered)).text == "2 messages"
    assert (await provider.generate(answered)).text == "2 messages"
    assert (await provider.generate(request(UserMessage("Hello")))).text == "fallback"
