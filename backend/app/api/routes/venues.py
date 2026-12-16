from fastapi import APIRouter, Path

from app.api.deps import SessionDep
from app.core.errors import NotFound
from app.repositories import venues as venues_repo
from app.schemas.venue import TableOut, VenueOut

router = APIRouter(prefix="/api/venues", tags=["venues"])

Slug = Path(pattern=r"^[a-z0-9-]{1,64}$")


@router.get("")
async def list_venues(session: SessionDep) -> list[VenueOut]:
    return [VenueOut.model_validate(v) for v in await venues_repo.list_all(session)]


@router.get("/{slug}")
async def get_venue(session: SessionDep, slug: str = Slug) -> VenueOut:
    venue = await venues_repo.get_by_slug(session, slug)
    if venue is None:
        raise NotFound("Venue not found")
    return VenueOut.model_validate(venue)


@router.get("/{slug}/tables")
async def list_tables(session: SessionDep, slug: str = Slug) -> list[TableOut]:
    venue = await venues_repo.get_by_slug(session, slug)
    if venue is None:
        raise NotFound("Venue not found")
    return [
        TableOut.model_validate(t) for t in await venues_repo.tables_for_venue(session, venue.id)
    ]
