"""500 different users try to hold the same table at the same moment, through the full
HTTP stack. Exactly one may win; everyone else must get a clean 409."""

import asyncio
from collections import Counter

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from app.core.db import SessionFactory
from app.models import Booking
from tests.helpers import admit, first_table, hold, make_users

pytestmark = [pytest.mark.asyncio(loop_scope="session"), pytest.mark.race]

ATTEMPTS = 500


async def test_500_concurrent_holds_exactly_one_succeeds(client: AsyncClient) -> None:
    table = await first_table(slug="palm-lagoon")
    users = await make_users(ATTEMPTS)
    await admit(table.venue_id, [uid for uid, _ in users])

    start = asyncio.Event()

    async def attempt(token: str) -> int:
        await start.wait()  # line everyone up, then release them together
        return await hold(client, token, table.id)

    tasks = [asyncio.create_task(attempt(token)) for _, token in users]
    await asyncio.sleep(0)
    start.set()
    results = Counter(await asyncio.gather(*tasks))

    print(f"\nrace results: {dict(results)}")
    assert results == {201: 1, 409: ATTEMPTS - 1}
    async with SessionFactory() as s:
        rows = await s.scalar(
            select(func.count()).select_from(Booking).where(Booking.table_id == table.id)
        )
    assert rows == 1
