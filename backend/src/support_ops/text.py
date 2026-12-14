"""Text that PostgreSQL can store: valid Unicode without NUL characters."""

from typing import Annotated, Any

from pydantic import AfterValidator


def storable(value: Any) -> Any:
    """A copy of a JSON value without the characters that cannot be stored."""
    match value:
        case str():
            return value.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")
        case dict():
            return {storable(key): storable(item) for key, item in value.items()}
        case list():
            return [storable(item) for item in value]
        case _:
            return value


def _reject_unstorable[ValueT](value: ValueT) -> ValueT:
    if storable(value) != value:
        raise ValueError("contains characters that are not allowed")
    return value


# For input from people, which is refused rather than silently changed.
InputText = Annotated[str, AfterValidator(_reject_unstorable)]
InputObject = Annotated[dict[str, Any], AfterValidator(_reject_unstorable)]
