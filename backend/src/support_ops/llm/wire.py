"""What the HTTP adapters share: sorting failures, and reading answers that may be anything."""

import json
import math
import re
from collections.abc import Mapping
from typing import Annotated, Any

from pydantic import BaseModel, Field, ValidationError

from support_ops.db.base import JsonObject
from support_ops.llm.base import (
    ModelAccessError,
    ModelProtocolError,
    ModelRejectedError,
    ModelUnavailableError,
)

TEMPORARY_STATUSES = frozenset({408, 409, 429})
ACCESS_STATUSES = frozenset({401, 402, 403})
MAX_NESTING = 50

# Bounded so that a broken server cannot report a number that the database cannot store.
TokenCount = Annotated[int, Field(ge=0, le=100_000_000)]


def failure_for_status(
    status: int, headers: Mapping[str, str], request_id: str | None
) -> ModelUnavailableError | ModelRejectedError:
    """The typed error for an HTTP error answer.

    The body is left out because providers quote parts of the request in it.
    """
    message = f"HTTP {status}, request {request_id}"
    advice = headers.get("x-should-retry")
    temporary = status in TEMPORARY_STATUSES or status >= 500
    if advice == "true" or (temporary and advice != "false"):
        return ModelUnavailableError(message, retry_after=_seconds(headers.get("retry-after")))
    if status in ACCESS_STATUSES:
        return ModelAccessError(message)
    return ModelRejectedError(message)


def _seconds(value: str | None) -> float | None:
    try:
        seconds = float(value or "")
    except ValueError:
        return None
    return seconds if math.isfinite(seconds) and seconds >= 0 else None


def parse_json(text: str) -> Any:
    """Decode JSON, or raise ValueError.

    Stricter than ``json.loads``, which lets through infinite numbers and nesting that
    PostgreSQL or a recursive function would choke on later.
    """
    try:
        value = json.loads(text, parse_constant=_not_a_number, parse_float=_finite)
    except RecursionError:
        raise ValueError("nested too deeply") from None
    if _is_deeper_than(value, MAX_NESTING):
        raise ValueError("nested too deeply")
    return value


def _not_a_number(name: str) -> float:
    raise ValueError(f"{name} is not JSON")


def _finite(digits: str) -> float:
    value = float(digits)
    if not math.isfinite(value):
        raise ValueError("number out of range")
    return value


def _is_deeper_than(value: Any, levels: int) -> bool:
    children = (
        value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    )
    return any(levels == 0 or _is_deeper_than(child, levels - 1) for child in children)


def read_answer[AnswerT: BaseModel](schema: type[AnswerT], body: str) -> tuple[AnswerT, Any]:
    """Validate a response body. Returns it both parsed and as plain JSON."""
    try:
        raw = parse_json(body)
        return schema.model_validate(raw), raw
    except ValidationError as error:
        # Only the places. The values could contain a customer's data.
        places = {".".join(map(str, item["loc"])) for item in error.errors(include_input=False)}
        raise ModelProtocolError(f"unexpected answer at {sorted(places)}"[:500]) from None
    except ValueError:
        raise ModelProtocolError("the answer is not valid JSON") from None


# A model can invent a tool name or write arguments that are not an object. The call was
# refused, but it stays in the conversation, where the provider would reject either one.


def sendable_name(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]", "_", name)[:64] or "unnamed"


def sendable_arguments(arguments: Any) -> JsonObject:
    return arguments if isinstance(arguments, dict) else {"invalid_arguments": arguments}
