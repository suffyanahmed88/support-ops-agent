"""Request context: identifiers, access log, payload limit and the last-resort 500."""

import re
import time
import uuid

import structlog
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from support_ops.api.problems import problem
from support_ops.logging import get_logger
from support_ops.metrics import count_request

logger = get_logger(__name__)

REQUEST_ID_HEADER = "X-Request-ID"
# The API serves JSON only, so nothing it returns may be framed, sniffed or cached.
SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "X-Content-Type-Options": "nosniff",
}
_SAFE_REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp, *, max_body_bytes: int, security_headers: bool) -> None:
        self.app = app
        self.security_headers = SECURITY_HEADERS if security_headers else {}
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        supplied = headers.get(REQUEST_ID_HEADER, "")
        # A caller's identifier ends up in logs and the audit trail, so it is only
        # accepted when it cannot be used to forge either.
        request_id = supplied if _SAFE_REQUEST_ID.fullmatch(supplied) else uuid.uuid4().hex
        with structlog.contextvars.bound_contextvars(request_id=request_id):
            if scope["type"] == "http":
                await self._http(scope, receive, send, headers, request_id)
            else:
                await self.app(scope, receive, send)

    async def _http(
        self, scope: Scope, receive: Receive, send: Send, headers: Headers, request_id: str
    ) -> None:
        started = time.perf_counter()
        status: int | None = None

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                response_headers = MutableHeaders(scope=message)
                response_headers[REQUEST_ID_HEADER] = request_id
                response_headers.update(self.security_headers)
            await send(message)

        try:
            app = self._reject_body(headers) or self.app
            await app(scope, receive, send_with_id)
        except Exception:
            logger.exception("request.failed", method=scope["method"], path=scope["path"])
            if status is not None:
                raise  # the response has already started, so the connection must break
            response = problem(500, "internal_error", "An unexpected error occurred.")
            await response(scope, receive, send_with_id)
        finally:
            seconds = time.perf_counter() - started
            # The router has put the matched route into the scope by now.
            route = getattr(scope.get("route"), "path", None)
            count_request(scope["method"], route, status, seconds)
            logger.info(
                "request.finished",
                method=scope["method"],
                path=scope["path"],
                status=status,
                duration_ms=round(seconds * 1000, 1),
            )

    def _reject_body(self, headers: Headers) -> ASGIApp | None:
        """Require a declared length, which the server enforces, and cap it."""
        if "transfer-encoding" in headers:
            return problem(411, "length_required", "Send a Content-Length header.")
        length = headers.get("content-length", "0")
        if not length.isdecimal() or int(length) > self.max_body_bytes:
            return problem(
                413, "payload_too_large", f"The body may not exceed {self.max_body_bytes} bytes."
            )
        return None
