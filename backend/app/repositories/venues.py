import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Venue, VenueTable


async def list_all(session: AsyncSession) -> Sequence[Venue]:
    return (await session.scalars(select(Venue).order_by(Venue.name))).all()


async def get_by_slug(session: AsyncSession, slug: str) -> Venue | None:
    venue: Venue | None = await session.scalar(select(Venue).where(Venue.slug == slug))
    return venue


async def tables_for_venue(session: AsyncSession, venue_id: uuid.UUID) -> Sequence[VenueTable]:
    return (
        await session.scalars(
            select(VenueTable).where(VenueTable.venue_id == venue_id).order_by(VenueTable.label)
        )
    ).all()


async def get_table(session: AsyncSession, table_id: uuid.UUID) -> VenueTable | None:
    table: VenueTable | None = await session.get(VenueTable, table_id)
    return table


async def lock_table(session: AsyncSession, table_id: uuid.UUID) -> VenueTable | None:
    """SELECT ... FOR UPDATE on the table row: the serialisation point for booking it."""
    table: VenueTable | None = await session.scalar(
        select(VenueTable)
        .where(VenueTable.id == table_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return table
