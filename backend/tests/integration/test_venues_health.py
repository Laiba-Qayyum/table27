import pytest
from httpx import AsyncClient

# One event loop for the whole run: the app's DB/Redis pools are module globals.
pytestmark = pytest.mark.asyncio(loop_scope="session")


async def test_list_venues_and_tables(client: AsyncClient) -> None:
    r = await client.get("/api/venues")
    assert r.status_code == 200
    venues = r.json()
    assert len(venues) == 4
    slug = venues[0]["slug"]
    tables = (await client.get(f"/api/venues/{slug}/tables")).json()
    assert len(tables) > 0
    assert all(0 <= t["x"] <= 100 and 0 <= t["y"] <= 100 for t in tables)


async def test_unknown_venue_404(client: AsyncClient) -> None:
    assert (await client.get("/api/venues/nope")).status_code == 404


async def test_invalid_slug_rejected(client: AsyncClient) -> None:
    assert (await client.get("/api/venues/'%20OR%201=1--")).status_code == 422


async def test_health(client: AsyncClient) -> None:
    assert (await client.get("/health/live")).json() == {"status": "ok"}
    r = await client.get("/health/ready")
    assert r.status_code == 200 and r.json()["checks"]["postgres"] == "ok"


async def test_request_id_echoed_and_generated(client: AsyncClient) -> None:
    r = await client.get("/health/live", headers={"X-Request-ID": "abc12345-test"})
    assert r.headers["x-request-id"] == "abc12345-test"
    r2 = await client.get("/health/live", headers={"X-Request-ID": "<script>"})
    assert r2.headers["x-request-id"] != "<script>"
