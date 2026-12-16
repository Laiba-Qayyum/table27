from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import engine
from app.core.metrics import render
from app.core.redis import redis_client

router = APIRouter(tags=["health"])


@router.get("/health/live")
async def live() -> dict[str, str]:
    """Process is up. Used by the container healthcheck."""
    return {"status": "ok"}


@router.get("/health/ready")
async def ready() -> JSONResponse:
    """Dependencies reachable. Postgres is required; Redis is degraded-but-serving."""
    checks: dict[str, str] = {}
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["postgres"] = "ok"
    except Exception:
        checks["postgres"] = "down"
    try:
        await redis_client.ping()
        checks["redis"] = "ok"
    except Exception:
        checks["redis"] = "down"
    healthy = checks["postgres"] == "ok"
    status = "ok" if healthy and checks["redis"] == "ok" else ("degraded" if healthy else "down")
    return JSONResponse({"status": status, "checks": checks}, status_code=200 if healthy else 503)


@router.get("/api/config")
async def public_config() -> dict[str, str]:
    """Non-secret settings the browser needs at runtime (no rebuild to change them)."""
    settings = get_settings()
    return {
        "turnstile_site_key": settings.turnstile_site_key,
        "payment_provider": settings.payment_provider,
    }


@router.get("/metrics", include_in_schema=False)
async def metrics() -> Response:
    """Scraped by Prometheus on the internal network; nginx returns 404 for it publicly."""
    body, content_type = render()
    return Response(body, media_type=content_type)
