"""Holds and bookings.

Double booking is prevented by two independent mechanisms:
1. Row lock: `SELECT ... FOR UPDATE` on the venue table serialises everyone trying to
   book the same table; the second caller waits, then sees the first one's hold.
2. DB constraint: partial unique index `uq_bookings_one_active_per_table`. If any code
   path ever skipped the lock, the insert would fail instead of double-booking.

Lock order is always user row -> table row -> booking row, which rules out deadlocks
between these code paths.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import Conflict, Forbidden, LimitExceeded, NotFound
from app.core.logging import get_logger
from app.core.metrics import HOLD_ATTEMPTS
from app.core.security import AccessClaims
from app.models import Booking, BookingStatus, Role
from app.repositories import bookings as bookings_repo
from app.repositories import users as users_repo
from app.repositories import venues as venues_repo
from app.services import audit, queue, realtime
from app.services.booking_state import transition

log = get_logger(__name__)


def now_utc() -> datetime:
    return datetime.now(UTC)


async def _expire_stale_hold_on_table(session: AsyncSession, table_id: uuid.UUID) -> None:
    """Lazily expire a timed-out hold. Correctness never depends on the background sweeper."""
    current = await bookings_repo.active_for_table(session, table_id)
    if current and current.status == BookingStatus.HELD and current.hold_expires_at <= now_utc():
        transition(current, BookingStatus.EXPIRED)
        audit.record(session, "booking.expired", entity_type="booking", entity_id=current.id)
        await session.flush()


async def create_hold(session: AsyncSession, user_id: uuid.UUID, table_id: uuid.UUID) -> Booking:
    settings = get_settings()

    table = await venues_repo.get_table(session, table_id)
    if table is None:
        raise NotFound("Table not found")
    if not await queue.is_admitted(table.venue_id, user_id):
        raise Forbidden("Join the queue for this venue first")

    # Fast path without locks: once a table is taken, most attempts on it would otherwise
    # queue on the row lock just to learn that, holding a DB connection while they wait.
    # The authoritative check is repeated below, under the lock.
    if await bookings_repo.has_live_booking(session, table_id, now_utc()):
        await session.rollback()
        HOLD_ATTEMPTS.labels("conflict_fast").inc()
        raise Conflict("Sorry, this table was just taken")

    if await users_repo.lock_by_id(session, user_id) is None:  # serialises this user's holds
        raise NotFound("User not found")
    await venues_repo.lock_table(session, table_id)  # serialises this table
    await _expire_stale_hold_on_table(session, table_id)

    if await bookings_repo.active_for_table(session, table_id):
        await session.rollback()
        HOLD_ATTEMPTS.labels("conflict").inc()
        raise Conflict("Sorry, this table was just taken")

    now = now_utc()
    if (
        await bookings_repo.count_live_holds(session, user_id, now)
        >= settings.max_active_holds_per_user
    ):
        await session.rollback()
        HOLD_ATTEMPTS.labels("user_limit").inc()
        raise LimitExceeded(
            f"You can hold at most {settings.max_active_holds_per_user} tables at once"
        )

    booking = Booking(
        id=uuid.uuid4(),
        user_id=user_id,
        table_id=table_id,
        status=BookingStatus.HELD,
        amount_cents=table.price_cents,
        hold_expires_at=now + timedelta(seconds=settings.hold_ttl_seconds),
    )
    session.add(booking)
    try:
        await session.flush()
    except IntegrityError as exc:  # the constraint backstop; unreachable while locks hold
        await session.rollback()
        log.error("double_booking_blocked_by_constraint", table_id=str(table_id))
        HOLD_ATTEMPTS.labels("constraint_backstop").inc()
        raise Conflict("Sorry, this table was just taken") from exc

    audit.record(
        session,
        "booking.hold",
        actor_id=user_id,
        entity_type="booking",
        entity_id=booking.id,
        table_id=str(table_id),
    )
    await session.commit()
    HOLD_ATTEMPTS.labels("success").inc()
    await realtime.publish_table_state(table.venue_id, table_id, "held")
    return booking


async def get_for_actor(
    session: AsyncSession, actor: AccessClaims, booking_id: uuid.UUID
) -> Booking:
    """Object-level authorization: owners and admins only. Others get 404, not 403, so
    booking ids can't be probed for existence."""
    booking = await bookings_repo.get(session, booking_id)
    if booking is None or (booking.user_id != actor.user_id and actor.role != Role.ADMIN.value):
        raise NotFound("Booking not found")
    return booking


async def list_for_user(
    session: AsyncSession, user_id: uuid.UUID
) -> list[tuple[Booking, str, str, str]]:
    return await bookings_repo.list_for_user(session, user_id)


async def cancel_hold(session: AsyncSession, actor: AccessClaims, booking_id: uuid.UUID) -> Booking:
    await get_for_actor(session, actor, booking_id)  # authz before taking any lock
    booking = await bookings_repo.lock(session, booking_id)
    assert booking is not None
    transition(booking, BookingStatus.CANCELLED)  # only legal from HELD
    audit.record(
        session,
        "booking.cancel",
        actor_id=actor.user_id,
        entity_type="booking",
        entity_id=booking.id,
    )
    await session.commit()
    table = await venues_repo.get_table(session, booking.table_id)
    if table:
        await realtime.publish_table_state(table.venue_id, table.id, "available")
    return booking


async def expire_stale_holds(session: AsyncSession, batch_size: int = 500) -> int:
    """Background sweeper (Celery beat). Only frees tables sooner on the live map;
    holds are already treated as expired by every read and write path."""
    stale = await bookings_repo.lock_expired_holds(session, now_utc(), batch_size)
    for booking in stale:
        transition(booking, BookingStatus.EXPIRED)
        audit.record(session, "booking.expired", entity_type="booking", entity_id=booking.id)
    await session.commit()
    for booking in stale:
        table = await venues_repo.get_table(session, booking.table_id)
        if table:
            await realtime.publish_table_state(table.venue_id, table.id, "available")
    return len(stale)


TableStateName = Literal["available", "held", "booked"]
_STATE_NAMES: dict[BookingStatus | None, TableStateName] = {
    None: "available",
    BookingStatus.HELD: "held",
    BookingStatus.CONFIRMED: "booked",
}


async def venue_availability(
    session: AsyncSession, venue_id: uuid.UUID
) -> dict[uuid.UUID, TableStateName]:
    rows = await bookings_repo.venue_availability(session, venue_id, now_utc())
    return {table_id: _STATE_NAMES[status] for table_id, status in rows}
