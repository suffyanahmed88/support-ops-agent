"""Choosing the model provider from the settings.

An adapter is imported only when it is used. Each SDK takes tens of megabytes and, on a
cold start, seconds to load.
"""

from support_ops.config import Settings
from support_ops.llm.base import ModelProvider
from support_ops.llm.demo import demo_provider
from support_ops.llm.pricing import ANTHROPIC_PRICES

SCRIPTED = "scripted"
DEFAULT_ANTHROPIC_MODEL = "claude-opus-5-5"


class ProviderNotConfiguredError(Exception):
    """The selected provider lacks a setting it cannot work without."""


def provider_name(settings: Settings) -> str:
    """What ``build_provider(settings).name`` will be, without needing a key."""
    match settings.model_provider:
        case "scripted":
            return SCRIPTED
        case "anthropic":
            return f"anthropic/{settings.model_name or DEFAULT_ANTHROPIC_MODEL}"
        case "openai_compatible":
            return f"openai-compatible/{_required(settings, 'model_name')}"


def build_provider(settings: Settings) -> ModelProvider:
    """Called only where runs are executed, so a pure API process needs no model key."""
    match settings.model_provider:
        case "scripted":
            return demo_provider()
        case "anthropic":
            from support_ops.llm.anthropic_api import AnthropicProvider

            model = settings.model_name or DEFAULT_ANTHROPIC_MODEL
            return AnthropicProvider(
                name=provider_name(settings),
                api_key=_required(settings, "anthropic_api_key"),
                base_url=settings.anthropic_base_url,
                model=model,
                effort=settings.model_effort,
                timeout_seconds=settings.model_timeout_seconds,
                price=settings.model_price or ANTHROPIC_PRICES.get(model),
            )
        case "openai_compatible":
            from support_ops.llm.openai_compatible import OpenAICompatibleProvider

            return OpenAICompatibleProvider(
                name=provider_name(settings),
                api_key=_required(settings, "openai_api_key"),
                base_url=settings.openai_base_url,
                model=_required(settings, "model_name"),
                timeout_seconds=settings.model_timeout_seconds,
                price=settings.model_price,
            )


def _required(settings: Settings, name: str) -> str:
    value = getattr(settings, name)
    text = value.get_secret_value() if hasattr(value, "get_secret_value") else value
    if not text:
        raise ProviderNotConfiguredError(
            f"SUPPORTOPS_{name.upper()} must be set when the model provider is "
            f"{settings.model_provider!r}"
        )
    return str(text)
