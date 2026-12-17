from redis.asyncio import Redis

from app.core.config import get_settings

# Bounded timeouts: if Redis is down we want a fast, defined failure, not a hung request.
# Not too short: under CPU load the timer also counts event-loop delay, and a 0.5 s limit
# made healthy Redis calls "fail" (seen in the load test as spurious queue fail-opens).
redis_client: Redis = Redis.from_url(
    get_settings().redis_url,
    decode_responses=True,
    socket_connect_timeout=1.0,
    socket_timeout=2.0,
)
