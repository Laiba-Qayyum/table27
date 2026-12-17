import uuid
from datetime import UTC, datetime, timedelta

import jwt

from app.core import security
from app.core.config import get_settings


def test_password_hash_is_argon2id_and_verifies() -> None:
    h = security.hash_password("correct-horse-battery")
    assert h.startswith("$argon2id$")
    assert security.verify_password(h, "correct-horse-battery")
    assert not security.verify_password(h, "wrong-password")


def test_verify_password_with_no_user_is_false() -> None:
    assert not security.verify_password(None, "anything-at-all")


def test_access_token_roundtrip() -> None:
    uid = uuid.uuid4()
    claims = security.decode_access_token(security.create_access_token(uid, "user"))
    assert claims is not None and claims.user_id == uid and claims.role == "user"


def test_tampered_token_rejected() -> None:
    token = security.create_access_token(uuid.uuid4(), "user")
    header, payload, sig = token.split(".")
    assert security.decode_access_token(f"{header}.{payload}.{sig[::-1]}") is None


def test_alg_none_token_rejected() -> None:
    forged = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "role": "admin",
            "iss": "table27",
            "iat": datetime.now(UTC),
            "exp": datetime.now(UTC) + timedelta(hours=1),
        },
        key="",
        algorithm="none",
    )
    assert security.decode_access_token(forged) is None


def test_token_signed_with_other_secret_rejected() -> None:
    forged = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "role": "admin",
            "iss": "table27",
            "iat": datetime.now(UTC),
            "exp": datetime.now(UTC) + timedelta(hours=1),
        },
        key="attacker-chosen-secret-value-attacker-chosen",
        algorithm="HS256",
    )
    assert security.decode_access_token(forged) is None


def test_expired_token_rejected() -> None:
    settings = get_settings()
    expired = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "role": "user",
            "iss": settings.jwt_issuer,
            "iat": datetime.now(UTC) - timedelta(hours=2),
            "exp": datetime.now(UTC) - timedelta(hours=1),
        },
        key=settings.jwt_secret,
        algorithm="HS256",
    )
    assert security.decode_access_token(expired) is None


def test_refresh_token_stored_only_as_hash() -> None:
    raw, hashed = security.new_refresh_token()
    assert raw != hashed and len(hashed) == 64
    assert security.hash_refresh_token(raw) == hashed


async def test_password_hashing_does_not_block_the_event_loop() -> None:
    """Regression test for the load-test bottleneck: while Argon2 runs, other coroutines
    on the same loop must keep getting scheduled."""
    import asyncio
    import time

    ticks = 0

    async def heartbeat() -> None:
        nonlocal ticks
        while True:
            ticks += 1
            await asyncio.sleep(0.005)

    beat = asyncio.create_task(heartbeat())
    start = time.perf_counter()
    await security.hash_password_async("correct-horse-battery")
    elapsed = time.perf_counter() - start
    beat.cancel()
    # A blocked loop would give ~1 tick for the whole hash.
    assert ticks >= max(3, int(elapsed / 0.005) // 4)
