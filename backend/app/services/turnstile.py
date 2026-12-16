"""Cloudflare Turnstile verification for signup and login.

Disabled when TURNSTILE_SECRET_KEY is empty (local dev and tests); the app refuses to
start in production without it. If Cloudflare cannot be reached we fail closed (503),
consistent with the auth rate limiter.
"""

import httpx

from app.core.config import get_settings
from app.core.errors import DomainError, ServiceUnavailable
from app.core.logging import get_logger

VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
log = get_logger(__name__)


class CaptchaFailed(DomainError):
    status_code = 400
    code = "captcha_failed"


async def verify(token: str | None, remote_ip: str | None) -> None:
    secret = get_settings().turnstile_secret_key
    if not secret:
        return
    if not token:
        raise CaptchaFailed("Please complete the human check")
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.post(
                VERIFY_URL,
                data={"secret": secret, "response": token, "remoteip": remote_ip or ""},
            )
            result = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("turnstile_unreachable", error=type(exc).__name__)
        raise ServiceUnavailable("Human check unavailable, please retry") from exc
    if not result.get("success"):
        log.info("turnstile_rejected", codes=result.get("error-codes"))
        raise CaptchaFailed("Human check failed, please try again")
