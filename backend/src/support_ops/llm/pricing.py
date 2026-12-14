"""What a call cost, worked out from list prices.

The provider's invoice is the truth. This is an estimate for comparing runs: it ignores
discounts, and it cannot see calls that were cut off before they reported their usage.
"""

from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from support_ops.llm.base import Usage

MILLION = Decimal(1_000_000)

Dollars = Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]


class Price(BaseModel):
    """US dollars per million tokens."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    input: Dollars
    output: Dollars
    # Cached tokens cost the same as any other input unless stated.
    cache_read: Dollars | None = None
    cache_write: Dollars | None = None
    # Longer prompts are charged differently, so no price is given for them.
    max_prompt_tokens: int | None = None

    def cost(self, usage: Usage) -> Decimal | None:
        if self.max_prompt_tokens is not None and usage.input_tokens > self.max_prompt_tokens:
            return None
        cached = usage.cache_read_tokens + usage.cache_write_tokens
        uncached = max(usage.input_tokens - cached, 0)
        cache_read = self.input if self.cache_read is None else self.cache_read
        cache_write = self.input if self.cache_write is None else self.cache_write
        return (
            uncached * self.input
            + usage.cache_read_tokens * cache_read
            + usage.cache_write_tokens * cache_write
            + usage.output_tokens * self.output
        ) / MILLION


def _price(*dollars: str, max_prompt_tokens: int | None = None) -> Price:
    input_, output, cache_read, cache_write = map(Decimal, dollars)
    return Price(
        input=input_,
        output=output,
        cache_read=cache_read,
        cache_write=cache_write,
        max_prompt_tokens=max_prompt_tokens,
    )


# https://platform.claude.com/docs/en/about-claude/pricing, read on 2026-12-14.
# Cache writes are the five-minute kind, the only one the adapter asks for.
ANTHROPIC_PRICES = {
    "claude-opus-5-5": _price("4", "20", "0.20", "5"),
    "claude-sonnet-5-5": _price("2", "10", "0.10", "2.50"),
    "claude-haiku-5-5": _price("0.10", "0.50", "0.01", "0.125", max_prompt_tokens=100_000),
    "claude-fable-5-2": _price("8", "40", "0.20", "10"),
}
