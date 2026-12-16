import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.core.db import SessionFactory
from app.core.redis import redis_client
from app.models import Booking, BookingStatus, Role
from tests.conftest import bearer
from tests.helpers import admit, first_table, hold, make_users

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def test_hold_requires_queue_admission(client: AsyncClient) -> None:
    table = await first_table()
    [(_, token)] = await make_users(1)
    assert await hold(client, token, table.id) == 403
    r = await client.post("/api/venues/marina-skyline/queue", headers=bearer(token))
    assert r.json() == {"admitted": True, "position": 0, "degraded": False}
    assert await hold(client, token, table.id) == 201


async def test_second_user_gets_conflict(client: AsyncClient) -> None:
    table = await first_table()
    (a, ta), (b, tb) = await make_users(2)
    await admit(table.venue_id, [a, b])
    assert await hold(client, ta, table.id) == 201
    assert await hold(client, tb, table.id) == 409


async def test_hold_has_five_minute_expiry_and_table_price(client: AsyncClient) -> None:
    table = await first_table()
    [(uid, token)] = await make_users(1)
    await admit(table.venue_id, [uid])
    r = await client.post("/api/holds", json={"table_id": str(table.id)}, headers=bearer(token))
    body = r.json()
    expires = datetime.fromisoformat(body["hold_expires_at"])
    remaining = (expires - datetime.now(UTC)).total_seconds()
    assert 290 < remaining <= 300
    assert body["amount_cents"] == table.price_cents and body["status"] == "held"


async def test_per_user_hold_limit(client: AsyncClient) -> None:
    limit = get_settings().max_active_holds_per_user
    tables = [await first_table(offset=i) for i in range(limit + 1)]
    [(uid, token)] = await make_users(1)
    await admit(tables[0].venue_id, [uid])
    for t in tables[:limit]:
        assert await hold(client, token, t.id) == 201
    assert await hold(client, token, tables[limit].id) == 429


async def test_expired_hold_is_released_without_the_worker(client: AsyncClient) -> None:
    table = await first_table()
    (a, ta), (b, tb) = await make_users(2)
    await admit(table.venue_id, [a, b])
    assert await hold(client, ta, table.id) == 201
    async with SessionFactory() as s:  # time-travel A's hold into the past
        await s.execute(
            update(Booking).values(hold_expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
        await s.commit()
    avail = (await client.get("/api/venues/marina-skyline/availability")).json()
    assert {"table_id": str(table.id), "state": "available"} in avail

    assert await hold(client, tb, table.id) == 201
    async with SessionFactory() as s:
        statuses = (await s.scalars(select(Booking.status).order_by(Booking.created_at))).all()
    assert statuses == [BookingStatus.EXPIRED, BookingStatus.HELD]


async def test_availability_reflects_hold(client: AsyncClient) -> None:
    table = await first_table()
    [(uid, token)] = await make_users(1)
    await admit(table.venue_id, [uid])
    await hold(client, token, table.id)
    avail = (await client.get("/api/venues/marina-skyline/availability")).json()
    assert {"table_id": str(table.id), "state": "held"} in avail


async def test_object_level_authorization_on_bookings(client: AsyncClient) -> None:
    table = await first_table()
    (owner, t_owner), (_, t_other) = await make_users(2)
    [(_, t_admin)] = await make_users(1, Role.ADMIN)
    await admit(table.venue_id, [owner])
    r = await client.post("/api/holds", json={"table_id": str(table.id)}, headers=bearer(t_owner))
    booking_id = r.json()["id"]

    # Another user can neither read nor cancel it, and can't tell that it exists.
    assert (
        await client.get(f"/api/bookings/{booking_id}", headers=bearer(t_other))
    ).status_code == 404
    r = await client.post(f"/api/bookings/{booking_id}/cancel", headers=bearer(t_other))
    assert r.status_code == 404
    assert (await client.get("/api/bookings", headers=bearer(t_other))).json() == []

    # Admin can read; owner can cancel; the table is free again.
    assert (
        await client.get(f"/api/bookings/{booking_id}", headers=bearer(t_admin))
    ).status_code == 200
    r = await client.post(f"/api/bookings/{booking_id}/cancel", headers=bearer(t_owner))
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    # Cancelling twice is an invalid transition.
    r = await client.post(f"/api/bookings/{booking_id}/cancel", headers=bearer(t_owner))
    assert r.status_code == 409


async def test_unknown_table_and_bad_ids(client: AsyncClient) -> None:
    [(uid, token)] = await make_users(1)
    r = await client.post("/api/holds", json={"table_id": str(uuid.uuid4())}, headers=bearer(token))
    assert r.status_code == 404
    r = await client.post("/api/holds", json={"table_id": "1 OR 1=1"}, headers=bearer(token))
    assert r.status_code == 422


async def test_db_constraint_blocks_double_booking_even_without_locks() -> None:
    """Defense in depth: bypass the service entirely and insert two active bookings."""
    table = await first_table()
    (a, _), (b, _) = await make_users(2)
    expires = datetime.now(UTC) + timedelta(minutes=5)
    async with SessionFactory() as s:
        s.add(
            Booking(
                user_id=a,
                table_id=table.id,
                status=BookingStatus.HELD,
                amount_cents=100,
                hold_expires_at=expires,
            )
        )
        await s.commit()
        s.add(
            Booking(
                user_id=b,
                table_id=table.id,
                status=BookingStatus.CONFIRMED,
                amount_cents=100,
                hold_expires_at=expires,
            )
        )
        with pytest.raises(IntegrityError, match="uq_bookings_one_active_per_table"):
            await s.commit()


async def test_queue_orders_users_when_full(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "queue_max_active", 1)
    (_, t1), (_, t2), (_, t3) = await make_users(3)
    url = "/api/venues/desert-bloom/queue"
    assert (await client.post(url, headers=bearer(t1))).json()["admitted"] is True
    assert (await client.post(url, headers=bearer(t2))).json() == {
        "admitted": False,
        "position": 1,
        "degraded": False,
    }
    assert (await client.post(url, headers=bearer(t3))).json()["position"] == 2
    # Polling again keeps your place rather than re-queuing at the back.
    assert (await client.post(url, headers=bearer(t2))).json()["position"] == 1


async def test_queue_fails_open_when_redis_is_down(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def boom(*_: object, **__: object) -> None:
        raise ConnectionError("redis down")

    monkeypatch.setattr(redis_client, "eval", boom)
    monkeypatch.setattr(redis_client, "zscore", boom)
    monkeypatch.setattr(redis_client, "publish", boom)
    table = await first_table()
    [(_, token)] = await make_users(1)
    r = await client.post("/api/venues/marina-skyline/queue", headers=bearer(token))
    assert r.json() == {"admitted": True, "position": 0, "degraded": True}
    # Booking still works and is still protected by Postgres.
    assert await hold(client, token, table.id) == 201
