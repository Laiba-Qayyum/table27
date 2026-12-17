from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import TimeoutError as PoolTimeout

from app.api.middleware import request_context, security_headers
from app.api.routes import admin, auth, bookings, health, payments, venues
from app.core.config import get_settings
from app.core.context import request_id_var
from app.core.db import engine
from app.core.errors import DomainError
from app.core.logging import configure_logging, get_logger

settings = get_settings()
configure_logging(settings.log_level)
log = get_logger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    log.info(
        "startup", environment=settings.environment, payment_provider=settings.payment_provider
    )
    yield
    await engine.dispose()


app = FastAPI(
    title="Table27 API",
    lifespan=lifespan,
    # Interactive docs only outside production.
    docs_url=None if settings.environment == "production" else "/api/docs",
    openapi_url=None if settings.environment == "production" else "/api/openapi.json",
    redoc_url=None,
)

app.middleware("http")(security_headers)
app.middleware("http")(request_context)  # outermost: wraps everything, incl. headers


def _error(status: int, code: str, message: str, **extra: object) -> JSONResponse:
    body = {
        "error": {"code": code, "message": message, "request_id": request_id_var.get(), **extra}
    }
    return JSONResponse(body, status_code=status)


@app.exception_handler(DomainError)
async def domain_error_handler(_: Request, exc: DomainError) -> JSONResponse:
    return _error(exc.status_code, exc.code, exc.message)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    # Echo field locations and messages only, never the submitted values (could be passwords).
    fields = [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]
    return _error(422, "validation_error", "Invalid request", fields=fields)


@app.exception_handler(PoolTimeout)
async def overloaded_handler(_: Request, exc: PoolTimeout) -> JSONResponse:
    """Defined overload behaviour: shed load quickly instead of a 30 s hang and a 500."""
    log.warning("db_pool_exhausted")
    response = _error(503, "overloaded", "We're very busy right now, please retry in a moment")
    response.headers["Retry-After"] = "2"
    return response


@app.exception_handler(Exception)
async def unhandled_error_handler(_: Request, exc: Exception) -> JSONResponse:
    log.exception("unhandled_error", error_type=type(exc).__name__)
    return _error(500, "internal_error", "Something went wrong")


app.include_router(health.router)
app.include_router(auth.router)
app.include_router(venues.router)
app.include_router(venues.ws_router)
app.include_router(bookings.router)
app.include_router(payments.router)
app.include_router(admin.router)
