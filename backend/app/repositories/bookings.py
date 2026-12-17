import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ACTIVE_STATUSES, Booking, BookingStatus, Venue, VenueTable


async def get(session: AsyncSession, booking_id: uuid.UUID) -> Booking | None:
    booking: Booking | None = await session.get(Booking, booking_id)
    return booking


async def lock(session: AsyncSession, booking_id: uuid.UUID) -> Booking | None:
    booking: Booking | None = await session.scalar(
        select(Booking)
        .where(Booking.id == booking_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return booking


async def active_for_table(session: AsyncSession, table_id: uuid.UUID) -> Booking | None:
    """The held/confirmed booking on a table, if any (at most one, by unique index)."""
    booking: Booking | None = await session.scalar(
        select(Booking).where(
            Booking.table_id == table_id,
            Booking.status.in_(ACTIVE_STATUSES),
        )
    )
    return booking


async def has_live_booking(session: AsyncSession, table_id: uuid.UUID, now: datetime) -> bool:
    """Lock-free read: is the table confirmed or under a hold that has not expired?"""
    found = await session.scalar(
        select(Booking.id)
        .where(
            Booking.table_id == table_id,
            or_(
                Booking.status == BookingStatus.CONFIRMED,
                and_(Booking.status == BookingStatus.HELD, Booking.hold_expires_at > now),
            ),
        )
        .limit(1)
    )
    return found is not None


async def count_live_holds(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> int:
    count = await session.scalar(
        select(func.count())
        .select_from(Booking)
        .where(
            Booking.user_id == user_id,
            Booking.status == BookingStatus.HELD,
            Booking.hold_expires_at > now,
        )
    )
    return count or 0


async def list_for_user(
    session: AsyncSession, user_id: uuid.UUID
) -> list[tuple[Booking, str, str, str]]:
    """(booking, venue name, venue slug, table label), newest first."""
    rows = await session.execute(
        select(Booking, Venue.name, Venue.slug, VenueTable.label)
        .join(VenueTable, VenueTable.id == Booking.table_id)
        .join(Venue, Venue.id == VenueTable.venue_id)
        .where(Booking.user_id == user_id)
        .order_by(Booking.created_at.desc())
    )
    return [(b, name, slug, label) for b, name, slug, label in rows.all()]


async def lock_expired_holds(session: AsyncSession, now: datetime, limit: int) -> Sequence[Booking]:
    """Batch of stale holds for the sweeper. SKIP LOCKED lets several workers run safely."""
    return (
        await session.scalars(
            select(Booking)
            .where(Booking.status == BookingStatus.HELD, Booking.hold_expires_at <= now)
            .order_by(Booking.hold_expires_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
    ).all()


async def venue_availability(
    session: AsyncSession, venue_id: uuid.UUID, now: datetime
) -> list[tuple[uuid.UUID, BookingStatus | None]]:
    """(table_id, live status or None) for every table of a venue, in one query.

    A hold past its expiry counts as free even if the sweeper hasn't run yet.
    """
    live = and_(
        Booking.table_id == VenueTable.id,
        or_(
            Booking.status == BookingStatus.CONFIRMED,
            and_(Booking.status == BookingStatus.HELD, Booking.hold_expires_at > now),
        ),
    )
    stmt = (
        select(VenueTable.id, Booking.status)
        .outerjoin(Booking, live)
        .where(VenueTable.venue_id == venue_id)
        .order_by(VenueTable.label)
    )
    return [(table_id, status) for table_id, status in (await session.execute(stmt)).all()]
