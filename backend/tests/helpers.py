"""Shared test helpers that talk to the DB/Redis directly (bypassing the API)."""

import time
import uuid

from httpx import AsyncClient
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionFactory
from app.core.redis import redis_client
from app.core.security import create_access_token
from app.models import Role, User, Venue, VenueTable
from app.services.queue import _keys

# One precomputed Argon2 hash: hashing 500 passwords would dominate test time.
_FAKE_HASH = (
    "$argon2id$v=19$m=65536,t=3,p=4$c2FsdHNhbHRzYWx0$0000000000000000000000000000000000000000000"
)


async def make_users(n: int, role: Role = Role.USER) -> list[tuple[uuid.UUID, str]]:
    """Insert n users and return (id, access_token) pairs."""
    users = [
        User(
            id=uuid.uuid4(),
            email=f"u{uuid.uuid4().hex[:12]}@example.com",
            password_hash=_FAKE_HASH,
            role=role,
        )
        for _ in range(n)
    ]
    async with SessionFactory() as s:
        s.add_all(users)
        await s.commit()
    return [(u.id, create_access_token(u.id, role.value)) for u in users]


async def first_table(slug: str = "marina-skyline", offset: int = 0) -> VenueTable:
    async with SessionFactory() as s:
        venue = await s.scalar(select(Venue).where(Venue.slug == slug))
        assert venue is not None
        tables = (
            await s.scalars(
                select(VenueTable).where(VenueTable.venue_id == venue.id).order_by(VenueTable.label)
            )
        ).all()
        return tables[offset]


async def admit(venue_id: uuid.UUID, user_ids: list[uuid.UUID]) -> None:
    """Put users straight into the venue's admitted set (skips the waiting room)."""
    expiry = time.time() + get_settings().queue_admission_ttl_seconds
    await redis_client.zadd(_keys(venue_id)[2], {str(u): expiry for u in user_ids})


async def hold(client: AsyncClient, token: str, table_id: uuid.UUID) -> int:
    r = await client.post(
        "/api/holds", json={"table_id": str(table_id)}, headers={"Authorization": f"Bearer {token}"}
    )
    return r.status_code
