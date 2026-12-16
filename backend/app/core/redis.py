from redis.asyncio import Redis

from app.core.config import get_settings

# Short timeouts: if Redis is down we want a fast, defined failure, not a hung request.
redis_client: "Redis[str]" = Redis.from_url(
    get_settings().redis_url,
    decode_responses=True,
    socket_connect_timeout=0.5,
    socket_timeout=0.5,
)
