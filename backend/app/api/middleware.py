import re
import time
import uuid
from collections.abc import Awaitable, Callable

import structlog
from fastapi import Request, Response

from app.core.context import client_ip_var, request_id_var
from app.core.logging import get_logger
from app.core.metrics import HTTP_LATENCY, HTTP_REQUESTS

log = get_logger("http")

_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")


async def request_context(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Attach a request id (reuse a sane incoming one, else generate), bind it to every log
    line, echo it back, and write one structured access-log line per request."""
    incoming = request.headers.get("x-request-id", "")
    request_id = incoming if _VALID_REQUEST_ID.match(incoming) else uuid.uuid4().hex
    client_ip = request.client.host if request.client else None

    request_id_var.set(request_id)
    client_ip_var.set(client_ip)
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(request_id=request_id)

    start = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers["X-Request-ID"] = request_id
        return response
    finally:
        duration = time.perf_counter() - start
        # Label by route template (/api/bookings/{booking_id}), never the raw path,
        # so metric cardinality stays bounded.
        route = getattr(request.scope.get("route"), "path", "unmatched")
        HTTP_REQUESTS.labels(request.method, route, str(status)).inc()
        HTTP_LATENCY.labels(request.method, route).observe(duration)
        log.info(
            "request",
            method=request.method,
            path=request.url.path,
            status=status,
            duration_ms=round(duration * 1000, 1),
            client_ip=client_ip,
        )


# JSON responses never need to load anything; docs pages are excluded (they load assets).
_API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"


async def security_headers(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("X-Frame-Options", "DENY")
    if not request.url.path.startswith(("/api/docs", "/api/openapi.json")):
        response.headers.setdefault("Content-Security-Policy", _API_CSP)
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response
