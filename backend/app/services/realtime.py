"""Best-effort live updates over Redis pub/sub.

Postgres is the source of truth. If Redis is down, publishes are dropped (and logged);
clients fall back to polling the availability endpoint, so nothing is lost but latency.
"""

import json
import uuid

from app.core.logging import get_logger
from app.core.metrics import DEGRADED
from app.core.redis import redis_client

log = get_logger(__name__)


def venue_channel(venue_id: uuid.UUID) -> str:
    return f"venue:{venue_id}:tables"


async def publish_table_state(venue_id: uuid.UUID, table_id: uuid.UUID, state: str) -> None:
    message = json.dumps({"table_id": str(table_id), "state": state})
    try:
        await redis_client.publish(venue_channel(venue_id), message)
    except Exception as exc:
        log.warning("realtime_publish_failed", error=type(exc).__name__)
        DEGRADED.labels("redis_pubsub").inc()
