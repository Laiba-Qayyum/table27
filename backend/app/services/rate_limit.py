"""Fixed-window rate limiting in Redis.

Behaviour when Redis is unreachable is chosen per call:
- fail_closed=True (login/signup): reject with 503. Brute-force protection must not
  silently disappear when Redis does.
- fail_closed=False (holds): allow and log. Postgres still prevents double booking,
  and the per-user hold limit still applies.
"""

import time

from app.core.errors import LimitExceeded, ServiceUnavailable
from app.core.logging import get_logger
from app.core.metrics import DEGRADED
from app.core.redis import redis_client

log = get_logger(__name__)


async def check(
    bucket: str, key: str, limit: int, window_seconds: int = 60, *, fail_closed: bool
) -> None:
    window = int(time.time() // window_seconds)
    redis_key = f"rl:{bucket}:{key}:{window}"
    try:
        async with redis_client.pipeline(transaction=True) as pipe:
            pipe.incr(redis_key)
            pipe.expire(redis_key, window_seconds)
            count, _ = await pipe.execute()
    except Exception as exc:
        log.warning(
            "rate_limit_unavailable",
            bucket=bucket,
            fail_closed=fail_closed,
            error=type(exc).__name__,
        )
        DEGRADED.labels("redis_rate_limit").inc()
        if fail_closed:
            raise ServiceUnavailable("Temporarily unavailable, please retry shortly") from exc
        return
    if int(count) > limit:
        log.warning("rate_limited", bucket=bucket)
        raise LimitExceeded("Too many requests, please slow down")
