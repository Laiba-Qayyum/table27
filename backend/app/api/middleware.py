import re
import time
import uuid
from collections.abc import Awaitable, Callable

import structlog
from fastapi import Request, Response

from app.core.context import client_ip_var, request_id_var
from app.core.logging import get_logger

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
        log.info(
            "request",
            method=request.method,
            path=request.url.path,
            status=status,
            duration_ms=round((time.perf_counter() - start) * 1000, 1),
            client_ip=client_ip,
        )
