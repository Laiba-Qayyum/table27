"""Virtual waiting room per venue, in Redis.

At most `queue_max_active` users per venue are "admitted" (may place holds) at a time.
Each admission lasts `queue_admission_ttl_seconds`. Everyone else waits in FIFO order and
must keep polling; anyone who stops polling for 60s loses their place.

The whole admit-or-queue decision is one Lua script, so it is atomic under concurrency.

Failure mode: the queue is a fairness tool, not a correctness tool (Postgres prevents
double booking). If Redis is unreachable we FAIL OPEN: users are treated as admitted and
the event is logged, rather than locking everyone out of the sale.
"""

import time
import uuid
from collections.abc import Awaitable
from dataclasses import dataclass
from typing import cast

from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.metrics import DEGRADED
from app.core.redis import redis_client

log = get_logger(__name__)

STALE_AFTER_SECONDS = 60

_ADMIT = """
local queue, seen, admitted = KEYS[1], KEYS[2], KEYS[3]
local user = ARGV[1]
local now, max_active, ttl, stale = tonumber(ARGV[2]), tonumber(ARGV[3]), tonumber(ARGV[4]), tonumber(ARGV[5])

redis.call('ZREMRANGEBYSCORE', admitted, '-inf', now)
if redis.call('ZSCORE', admitted, user) then return {1, 0} end

local gone = redis.call('ZRANGEBYSCORE', seen, '-inf', now - stale)
for _, u in ipairs(gone) do
  redis.call('ZREM', queue, u)
  redis.call('ZREM', seen, u)
end

redis.call('ZADD', queue, 'NX', now, user)
redis.call('ZADD', seen, now, user)

local rank = redis.call('ZRANK', queue, user)
local free = max_active - redis.call('ZCARD', admitted)
if rank < free then
  redis.call('ZREM', queue, user)
  redis.call('ZREM', seen, user)
  redis.call('ZADD', admitted, now + ttl, user)
  return {1, 0}
end
return {0, rank - free + 1}
"""


@dataclass(frozen=True)
class QueueStatus:
    admitted: bool
    position: int  # 0 when admitted
    degraded: bool = False  # True when Redis was unreachable and we failed open


def _keys(venue_id: uuid.UUID) -> list[str]:
    base = f"queue:{venue_id}"
    return [f"{base}:waiting", f"{base}:seen", f"{base}:admitted"]


async def join_or_poll(venue_id: uuid.UUID, user_id: uuid.UUID) -> QueueStatus:
    s = get_settings()
    try:
        args = [
            str(user_id),
            str(time.time()),
            str(s.queue_max_active),
            str(s.queue_admission_ttl_seconds),
            str(STALE_AFTER_SECONDS),
        ]
        # redis-py types eval() for both sync and async clients; ours is async.
        pending = cast(Awaitable[list[int]], redis_client.eval(_ADMIT, 3, *_keys(venue_id), *args))
        admitted, position = await pending
        return QueueStatus(admitted=bool(admitted), position=int(position))
    except Exception as exc:
        log.warning("queue_unavailable_fail_open", error=type(exc).__name__)
        DEGRADED.labels("redis_queue").inc()
        return QueueStatus(admitted=True, position=0, degraded=True)


async def is_admitted(venue_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    try:
        expiry = await redis_client.zscore(_keys(venue_id)[2], str(user_id))
    except Exception as exc:
        log.warning("queue_unavailable_fail_open", error=type(exc).__name__)
        DEGRADED.labels("redis_queue").inc()
        return True
    return expiry is not None and expiry > time.time()
