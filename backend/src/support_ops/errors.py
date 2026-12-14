"""Errors that a caller is expected to handle. The API renders them as problem details."""

from typing import Any


class AppError(Exception):
    """Base class. ``code`` is stable and meant for programs, ``detail`` for people."""

    status = 500
    code = "internal_error"

    def __init__(self, detail: str, *, code: str | None = None, **extra: Any) -> None:
        super().__init__(detail)
        self.detail = detail
        self.code = code or self.code
        self.extra = extra
        self.headers: dict[str, str] = {}


class AuthenticationError(AppError):
    status = 401
    code = "not_authenticated"

    def __init__(self, detail: str, *, code: str | None = None) -> None:
        super().__init__(detail, code=code)
        self.headers = {"WWW-Authenticate": "Bearer"}


class PermissionDeniedError(AppError):
    status = 403
    code = "permission_denied"


class NotFoundError(AppError):
    status = 404
    code = "not_found"


class ConflictError(AppError):
    status = 409
    code = "conflict"


class UnprocessableError(AppError):
    status = 422
    code = "unprocessable"


class RateLimitedError(AppError):
    status = 429
    code = "rate_limited"

    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__("Too many requests. Try again later.")
        self.headers = {"Retry-After": str(retry_after_seconds)}
