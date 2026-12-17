import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.db import SessionFactory
from app.models import AuditLog, User
from tests.conftest import bearer, signup

# One event loop for the whole run: the app's DB/Redis pools are module globals.
pytestmark = pytest.mark.asyncio(loop_scope="session")

CSRF = {"X-Requested-With": "table27"}


def with_refresh(client: AsyncClient, token: str) -> AsyncClient:
    """Make `token` the only refresh cookie the client will send."""
    client.cookies.clear()
    client.cookies.set("t27_refresh", token)
    return client


async def test_signup_then_me(client: AsyncClient) -> None:
    token = await signup(client, "Alice@Example.com")
    r = await client.get("/api/auth/me", headers=bearer(token))
    assert r.status_code == 200
    assert r.json()["email"] == "alice@example.com"  # normalised
    assert r.json()["role"] == "user"


async def test_signup_sets_strict_httponly_refresh_cookie(client: AsyncClient) -> None:
    r = await client.post(
        "/api/auth/signup", json={"email": "c@example.com", "password": "correct-horse-battery"}
    )
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/api/auth" in cookie


async def test_password_stored_as_argon2(client: AsyncClient) -> None:
    await signup(client, "hash@example.com")
    async with SessionFactory() as s:
        user = await s.scalar(select(User).where(User.email == "hash@example.com"))
    assert user is not None and user.password_hash.startswith("$argon2id$")


async def test_duplicate_email_conflict(client: AsyncClient) -> None:
    await signup(client, "dup@example.com")
    r = await client.post(
        "/api/auth/signup", json={"email": "DUP@example.com", "password": "correct-horse-battery"}
    )
    assert r.status_code == 409


async def test_login_wrong_password_and_unknown_email_look_identical(client: AsyncClient) -> None:
    await signup(client, "bob@example.com")
    wrong = await client.post(
        "/api/auth/login", json={"email": "bob@example.com", "password": "not-the-password"}
    )
    unknown = await client.post(
        "/api/auth/login", json={"email": "nobody@example.com", "password": "not-the-password"}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"]["message"] == unknown.json()["error"]["message"]


async def test_failed_login_is_audited(client: AsyncClient) -> None:
    await client.post(
        "/api/auth/login", json={"email": "x@example.com", "password": "not-the-password"}
    )
    async with SessionFactory() as s:
        actions = (await s.scalars(select(AuditLog.action))).all()
    assert "auth.login_failed" in actions


async def test_validation_error_does_not_echo_password(client: AsyncClient) -> None:
    r = await client.post("/api/auth/signup", json={"email": "bad", "password": "short-pw"})
    assert r.status_code == 422
    assert "short-pw" not in r.text


async def test_unknown_fields_rejected(client: AsyncClient) -> None:
    r = await client.post(
        "/api/auth/signup",
        json={"email": "m@example.com", "password": "correct-horse-battery", "role": "admin"},
    )
    assert r.status_code == 422


async def test_refresh_rotates_and_detects_reuse(client: AsyncClient) -> None:
    r = await client.post(
        "/api/auth/signup", json={"email": "r@example.com", "password": "correct-horse-battery"}
    )
    first = r.cookies["t27_refresh"]

    r2 = await with_refresh(client, first).post("/api/auth/refresh", headers=CSRF)
    assert r2.status_code == 200
    second = r2.cookies["t27_refresh"]
    assert second != first

    # Replaying the old token revokes the whole family, including the new one.
    replay = await with_refresh(client, first).post("/api/auth/refresh", headers=CSRF)
    assert replay.status_code == 401
    after = await with_refresh(client, second).post("/api/auth/refresh", headers=CSRF)
    assert after.status_code == 401


async def test_refresh_requires_csrf_header(client: AsyncClient) -> None:
    r = await client.post(
        "/api/auth/signup", json={"email": "csrf@example.com", "password": "correct-horse-battery"}
    )
    token = r.cookies["t27_refresh"]
    no_header = await with_refresh(client, token).post("/api/auth/refresh")
    assert no_header.status_code == 403
    evil_origin = await with_refresh(client, token).post(
        "/api/auth/refresh", headers={**CSRF, "Origin": "https://evil.example"}
    )
    assert evil_origin.status_code == 403


async def test_logout_revokes_refresh_token(client: AsyncClient) -> None:
    r = await client.post(
        "/api/auth/signup", json={"email": "lo@example.com", "password": "correct-horse-battery"}
    )
    token = r.cookies["t27_refresh"]
    assert (
        await with_refresh(client, token).post("/api/auth/logout", headers=CSRF)
    ).status_code == 204
    r2 = await with_refresh(client, token).post("/api/auth/refresh", headers=CSRF)
    assert r2.status_code == 401


async def test_me_requires_token(client: AsyncClient) -> None:
    assert (await client.get("/api/auth/me")).status_code == 401
    assert (await client.get("/api/auth/me", headers=bearer("garbage"))).status_code == 401


async def test_old_password_hashes_are_upgraded_on_login(client: AsyncClient) -> None:
    from argon2 import PasswordHasher

    from app.core import security

    await signup(client, "legacy@example.com")
    legacy = PasswordHasher(time_cost=3, memory_cost=65_536, parallelism=4)
    async with SessionFactory() as s:
        user = await s.scalar(select(User).where(User.email == "legacy@example.com"))
        assert user is not None
        user.password_hash = legacy.hash("correct-horse-battery")
        await s.commit()
    r = await client.post(
        "/api/auth/login",
        json={"email": "legacy@example.com", "password": "correct-horse-battery"},
    )
    assert r.status_code == 200
    async with SessionFactory() as s:
        user = await s.scalar(select(User).where(User.email == "legacy@example.com"))
    assert user is not None and not security.needs_rehash(user.password_hash)
    assert "m=19456,t=2,p=1" in user.password_hash
