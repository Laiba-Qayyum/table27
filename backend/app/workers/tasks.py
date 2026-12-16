import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.core.redis import redis_client
from app.services import bookings, payments
from app.services.payment_providers import get_provider
from app.workers.celery_app import celery_app

configure_logging(get_settings().log_level)
log = get_logger(__name__)
T = TypeVar("T")


def _run(job: Callable[[AsyncSession], Awaitable[T]]) -> T:
    """Each task runs in a fresh event loop, so it gets its own un-pooled engine."""

    async def main() -> T:
        engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                return await job(session)
        finally:
            await engine.dispose()
            # The shared Redis client's connections belong to this loop; drop them.
            await redis_client.aclose()

    return asyncio.run(main())


@celery_app.task(name="app.workers.tasks.expire_holds")  # type: ignore[misc]
def expire_holds() -> int:
    count = _run(bookings.expire_stale_holds)
    if count:
        log.info("holds_expired", count=count)
    return count


@celery_app.task(name="app.workers.tasks.process_refunds")  # type: ignore[misc]
def process_refunds() -> int:
    provider = get_provider()
    count = _run(lambda s: payments.process_pending_refunds(s, provider))
    if count:
        log.info("refunds_processed", count=count)
    return count
