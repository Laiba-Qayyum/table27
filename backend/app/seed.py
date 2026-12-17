"""Idempotent seed: fictional venues, their tables, and demo accounts.

All names are invented. Run with: python -m app.seed
"""

import asyncio
import os
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import SessionFactory, engine
from app.core.security import hash_password
from app.models import Role, Venue, VenueTable
from app.repositories import users as users_repo
from app.repositories import venues as venues_repo

DUBAI = timezone(timedelta(hours=4))
NYE = datetime(2026, 12, 31, 21, 0, tzinfo=DUBAI)

# (slug, name, area, description, zones: [(zone, rows, cols, capacity, price_aed)])
VENUES = [
    (
        "marina-skyline",
        "Skyline Terrace",
        "Dubai Marina",
        "Open-air terrace forty floors up with a direct line of sight to the midnight fireworks.",
        [("Edge", 1, 6, 6, 4500), ("Lounge", 2, 5, 4, 2500)],
    ),
    (
        "desert-bloom",
        "Desert Bloom Rooftop",
        "Downtown",
        "Garden rooftop with a live oud-to-house set that crosses midnight.",
        [("Garden", 2, 4, 4, 1800), ("Bar", 1, 6, 2, 900)],
    ),
    (
        "palm-lagoon",
        "Lagoon House",
        "Palm Jumeirah",
        "Beach club on the sand; cabanas, a DJ stage and a midnight drone show over the water.",
        [("Cabana", 1, 4, 8, 7500), ("Beach", 2, 6, 4, 2200)],
    ),
    (
        "creek-lantern",
        "Lantern Hall",
        "Al Seef",
        "Heritage courtyard by the creek with a long-table dinner and lanterns at midnight.",
        [("Courtyard", 3, 5, 6, 1500)],
    ),
]


def _tables(venue_id: uuid.UUID, zones: list[tuple[str, int, int, int, int]]) -> list[VenueTable]:
    """Lay rows out evenly from front (fireworks side, top) to back, zone after zone."""
    total_rows = sum(rows for _, rows, _, _, _ in zones)
    tables: list[VenueTable] = []
    row_index = 0
    for zone, rows, cols, capacity, price_aed in zones:
        for r in range(rows):
            y = 18 + (70 * row_index) // max(total_rows - 1, 1)
            for c in range(cols):
                tables.append(
                    VenueTable(
                        id=uuid.uuid4(),
                        venue_id=venue_id,
                        label=f"{zone[0]}{r * cols + c + 1}",
                        capacity=capacity,
                        price_cents=price_aed * 100,
                        zone=zone,
                        x=10 + (80 * c) // max(cols - 1, 1),
                        y=y,
                    )
                )
            row_index += 1
    return tables


async def seed_venues(session: AsyncSession) -> int:
    created = 0
    for slug, name, area, description, zones in VENUES:
        if await venues_repo.get_by_slug(session, slug):
            continue
        venue = Venue(
            id=uuid.uuid4(),
            slug=slug,
            name=name,
            area=area,
            description=description,
            event_starts_at=NYE,
        )
        session.add(venue)
        session.add_all(_tables(venue.id, zones))
        created += 1
    return created


async def seed_user(session: AsyncSession, email: str, password: str | None, role: Role) -> None:
    if not password or await users_repo.get_by_email(session, email):
        return
    users_repo.add(session, email, hash_password(password), role)


async def main() -> None:
    settings = get_settings()
    async with SessionFactory() as session:
        created = await seed_venues(session)
        # Demo accounts only exist when their passwords are provided via env (see .env.example).
        await seed_user(session, "admin@example.com", os.getenv("SEED_ADMIN_PASSWORD"), Role.ADMIN)
        if settings.environment != "production":
            await seed_user(session, "demo@example.com", os.getenv("SEED_DEMO_PASSWORD"), Role.USER)
        await session.commit()
    await engine.dispose()
    print(f"seed: {created} venue(s) created")


if __name__ == "__main__":
    asyncio.run(main())
