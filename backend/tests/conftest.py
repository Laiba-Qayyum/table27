"""Test setup: a dedicated database (table27_test), migrated from scratch once per run."""

import os

# Must happen before any app module is imported (settings are read at import time).
_base_url = os.environ.get(
    "DATABASE_URL", "postgresql+asyncpg://table27:table27@postgres:5432/table27"
)
os.environ["DATABASE_URL"] = _base_url.rsplit("/", 1)[0] + "/table27_test"
os.environ["ENVIRONMENT"] = "test"
os.environ["TURNSTILE_SECRET_KEY"] = ""
os.environ["PAYMENT_PROVIDER"] = "mock"
# The suite signs up hundreds of users from one IP; STRIDE tests lower these explicitly.
os.environ["RATE_LIMIT_AUTH_PER_MINUTE"] = "100000"
os.environ["RATE_LIMIT_HOLD_PER_MINUTE"] = "100000"
# The 500-way race test puts 500 requests on one process's pool at once; give every one
# time to reach a decision (production sheds load after 5 s with 503 instead).
os.environ["DB_POOL_TIMEOUT_SECONDS"] = "120"

from collections.abc import AsyncIterator  # noqa: E402

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.db import SessionFactory, engine  # noqa: E402
from app.core.redis import redis_client  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed_venues  # noqa: E402

# Tables wiped between tests; venues/tables are seeded once and kept.
PER_TEST_TABLES = [
    "audit_logs",
    "tickets",
    "payments",
    "webhook_events",
    "bookings",
    "refresh_tokens",
    "users",
]


def _migrate() -> None:
    import asyncio

    async def reset_schema() -> None:
        async with engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))
        await engine.dispose()

    asyncio.run(reset_schema())
    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(os.path.dirname(__file__), "..", "alembic"))
    command.upgrade(cfg, "head")


def pytest_sessionstart(session: pytest.Session) -> None:
    _migrate()


@pytest.fixture(scope="session", autouse=True)
async def seeded() -> AsyncIterator[None]:
    async with SessionFactory() as s:
        await seed_venues(s)
        await s.commit()
    yield
    await engine.dispose()


@pytest.fixture(autouse=True)
async def clean_state() -> AsyncIterator[None]:
    yield
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {', '.join(PER_TEST_TABLES)} CASCADE"))
    try:
        await redis_client.flushdb()
    except Exception:  # noqa: S110  (tests that stop Redis may leave it unreachable)
        pass


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


async def signup(client: AsyncClient, email: str, password: str = "correct-horse-battery") -> str:
    """Create a user via the API and return its access token."""
    r = await client.post("/api/auth/signup", json={"email": email, "password": password})
    assert r.status_code == 201, r.text
    token: str = r.json()["access_token"]
    return token


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
