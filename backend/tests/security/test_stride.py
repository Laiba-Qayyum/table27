"""One test per application-level attack in docs/THREAT_MODEL.md (STRIDE).

Each test name starts with the threat id. A passing test means the attack is blocked.
"""

import asyncio
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionFactory
from app.core.redis import redis_client
from app.main import app
from app.models import AuditLog, Role
from app.services import turnstile
from app.services.payment_providers import build_mock_event, sign_mock_payload
from tests.conftest import bearer, signup
from tests.helpers import admit, first_table, hold, make_users
from tests.integration.test_payments import checkout, confirmed_ticket, held_booking, key

pytestmark = pytest.mark.asyncio(loop_scope="session")
CSRF = {"X-Requested-With": "table27"}


# ------------------------------------------------------------------------ Spoofing


async def test_S1_credential_stuffing_is_rate_limited(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "rate_limit_auth_per_minute", 5)
    codes = [
        (
            await client.post(
                "/api/auth/login",
                json={"email": f"victim{i}@example.com", "password": "guess-guess-1"},
            )
        ).status_code
        for i in range(7)
    ]
    assert codes[:5] == [401] * 5 and codes[5:] == [429, 429]


async def test_S1b_password_guessing_on_one_account_is_limited_across_ips(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The per-email bucket still applies if the attacker rotates IPs."""
    monkeypatch.setattr(get_settings(), "rate_limit_auth_per_minute", 3)
    codes = []
    for i in range(5):
        # Simulate a fresh IP each time by clearing the per-IP bucket.
        ip_keys = [k async for k in redis_client.scan_iter("rl:login:ip:*")]
        if ip_keys:
            await redis_client.delete(*ip_keys)
        r = await client.post(
            "/api/auth/login",
            json={"email": "target@example.com", "password": f"guess-number-{i}"},
        )
        codes.append(r.status_code)
    assert codes[-1] == 429


async def test_S1c_auth_fails_closed_when_rate_limiter_is_down(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken_pipeline(*_: object, **__: object) -> None:
        raise ConnectionError("redis down")

    monkeypatch.setattr(redis_client, "pipeline", broken_pipeline)
    r = await client.post(
        "/api/auth/login", json={"email": "a@example.com", "password": "whatever-123"}
    )
    assert r.status_code == 503


async def test_S2_forged_jwt_rejected(client: AsyncClient) -> None:
    [(uid, _)] = await make_users(1)
    claims = {
        "sub": str(uid),
        "role": "admin",
        "iss": "table27",
        "iat": datetime.now(UTC),
        "exp": datetime.now(UTC) + timedelta(hours=1),
    }
    for forged in [
        jwt.encode(claims, "", algorithm="none"),
        jwt.encode(claims, "guessed-secret-guessed-secret-guessed-secret", algorithm="HS256"),
    ]:
        assert (await client.get("/api/admin/stats", headers=bearer(forged))).status_code == 401


async def test_S3_stolen_refresh_token_replay_revokes_session(client: AsyncClient) -> None:
    r = await client.post(
        "/api/auth/signup", json={"email": "s3@example.com", "password": "correct-horse-battery"}
    )
    stolen = r.cookies["t27_refresh"]
    client.cookies.clear()
    client.cookies.set("t27_refresh", stolen)
    legit = await client.post("/api/auth/refresh", headers=CSRF)  # victim rotates
    assert legit.status_code == 200
    client.cookies.clear()
    client.cookies.set("t27_refresh", stolen)
    assert (await client.post("/api/auth/refresh", headers=CSRF)).status_code == 401
    client.cookies.clear()
    client.cookies.set("t27_refresh", legit.cookies["t27_refresh"])
    assert (await client.post("/api/auth/refresh", headers=CSRF)).status_code == 401


async def test_S4_forged_payment_webhook_rejected(client: AsyncClient) -> None:
    token, booking_id, _ = await held_booking(client)
    payment = await checkout(client, token, booking_id, key())
    payload = build_mock_event("payment_succeeded", uuid.UUID(payment["id"]))
    r = await client.post(
        "/api/webhooks/mock",
        content=payload,
        headers={"X-Mock-Signature": sign_mock_payload(payload, "attacker-guess")},
    )
    assert r.status_code == 400


async def test_S5_forged_ticket_rejected(client: AsyncClient) -> None:
    [(_, admin)] = await make_users(1, Role.ADMIN)
    fake = f"T27.{'A' * 22}.{'B' * 22}"
    r = await client.post("/api/admin/scan", json={"payload": fake}, headers=bearer(admin))
    assert r.json()["result"] == "invalid"


async def test_S6_captcha_required_when_enabled(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        get_settings(), "turnstile_secret_key", "1x0000000000000000000000000000000AA"
    )
    r = await client.post(
        "/api/auth/signup", json={"email": "bot@example.com", "password": "correct-horse-battery"}
    )
    assert r.status_code == 400 and r.json()["error"]["code"] == "captcha_failed"

    async def cloudflare_says_no(*_: object, **__: object) -> None:
        raise turnstile.CaptchaFailed("Human check failed, please try again")

    monkeypatch.setattr(turnstile, "verify", cloudflare_says_no)
    r = await client.post(
        "/api/auth/signup",
        json={
            "email": "bot@example.com",
            "password": "correct-horse-battery",
            "turnstile_token": "fake",
        },
    )
    assert r.status_code == 400


# ----------------------------------------------------------------------- Tampering


async def test_T1_client_cannot_set_price_or_status(client: AsyncClient) -> None:
    table = await first_table()
    [(uid, token)] = await make_users(1)
    await admit(table.venue_id, [uid])
    r = await client.post(
        "/api/holds",
        json={"table_id": str(table.id), "amount_cents": 1, "status": "confirmed"},
        headers=bearer(token),
    )
    assert r.status_code == 422


async def test_T2_mass_assignment_of_role_rejected(client: AsyncClient) -> None:
    r = await client.post(
        "/api/auth/signup",
        json={"email": "t2@example.com", "password": "correct-horse-battery", "role": "admin"},
    )
    assert r.status_code == 422


@pytest.mark.parametrize(
    "path",
    [
        "/api/venues/x'%20OR%20'1'='1",
        "/api/venues/marina-skyline;DROP%20TABLE%20users",
        "/api/bookings/1%20OR%201=1",
    ],
)
async def test_T3_sql_injection_attempts_rejected(client: AsyncClient, path: str) -> None:
    [(_, token)] = await make_users(1)
    r = await client.get(path, headers=bearer(token))
    assert r.status_code in (404, 422)
    r = await client.post(
        "/api/auth/login", json={"email": "x@example.com", "password": "' OR '1'='1' --"}
    )
    assert r.status_code == 401  # treated as a literal string, not SQL


async def test_T4_replayed_webhook_has_no_second_effect(client: AsyncClient) -> None:
    token, booking_id, _ = await held_booking(client)
    payment = await checkout(client, token, booking_id, key())
    payload = build_mock_event("payment_succeeded", uuid.UUID(payment["id"]))
    sig = sign_mock_payload(payload, get_settings().mock_webhook_secret)
    first = await client.post(
        "/api/webhooks/mock", content=payload, headers={"X-Mock-Signature": sig}
    )
    replay = await client.post(
        "/api/webhooks/mock", content=payload, headers={"X-Mock-Signature": sig}
    )
    assert first.json()["status"] == "confirmed" and replay.json()["status"] == "duplicate"


async def test_T5_old_signed_webhook_rejected(client: AsyncClient) -> None:
    payload = build_mock_event("payment_succeeded", uuid.uuid4())
    old = sign_mock_payload(payload, get_settings().mock_webhook_secret, 1_600_000_000)
    r = await client.post("/api/webhooks/mock", content=payload, headers={"X-Mock-Signature": old})
    assert r.status_code == 400


# -------------------------------------------------------------------- Repudiation


async def test_R1_security_relevant_actions_are_audited_with_ip_and_request_id(
    client: AsyncClient,
) -> None:
    _, booking_id, qr = await confirmed_ticket(client)
    [(_, admin)] = await make_users(1, Role.ADMIN)
    await client.post("/api/admin/scan", json={"payload": qr}, headers=bearer(admin))
    async with SessionFactory() as s:
        rows = (await s.scalars(select(AuditLog))).all()
    actions = {r.action for r in rows}
    assert {
        "booking.hold",
        "payment.checkout",
        "booking.confirmed",
        "ticket.issued",
        "ticket.scan_valid",
    } <= actions
    api_rows = [r for r in rows if r.action in {"booking.hold", "ticket.scan_valid"}]
    assert all(r.request_id and r.ip for r in api_rows)


# ------------------------------------------------------------ Information disclosure


async def test_I1_idor_on_booking_returns_404(client: AsyncClient) -> None:
    _, booking_id, _ = await held_booking(client)
    [(_, attacker)] = await make_users(1)
    for path in [f"/api/bookings/{booking_id}", f"/api/bookings/{booking_id}/payments"]:
        assert (await client.get(path, headers=bearer(attacker))).status_code == 404


async def test_I2_idor_on_ticket_returns_404(client: AsyncClient) -> None:
    _, booking_id, _ = await confirmed_ticket(client)
    [(_, attacker)] = await make_users(1)
    r = await client.get(f"/api/bookings/{booking_id}/ticket", headers=bearer(attacker))
    assert r.status_code == 404


async def test_I3_login_does_not_reveal_which_emails_exist(client: AsyncClient) -> None:
    await signup(client, "exists@example.com")
    known = await client.post(
        "/api/auth/login", json={"email": "exists@example.com", "password": "wrong-password"}
    )
    unknown = await client.post(
        "/api/auth/login", json={"email": "ghost@example.com", "password": "wrong-password"}
    )
    assert known.status_code == unknown.status_code == 401
    assert known.json()["error"]["message"] == unknown.json()["error"]["message"]


async def test_I4_internal_errors_do_not_leak_details(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.repositories import venues as venues_repo

    async def explode(*_: object) -> None:
        raise RuntimeError("password=hunter2 at db-host-internal:5432")

    monkeypatch.setattr(venues_repo, "list_all", explode)
    # A client that returns the 500 response instead of re-raising the server exception.
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as raw:
        r = await raw.get("/api/venues")
    assert r.status_code == 500
    assert "hunter2" not in r.text and "db-host" not in r.text
    assert r.json()["error"]["request_id"]


async def test_I5_api_responses_are_not_renderable_or_cacheable(client: AsyncClient) -> None:
    """XSS defence in depth for the API: JSON can't be sniffed as HTML or framed."""
    r = await client.get("/api/venues")
    assert r.headers["content-type"].startswith("application/json")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in r.headers["content-security-policy"]
    assert r.headers["cache-control"] == "no-store"


# --------------------------------------------------------------- Denial of service


async def test_D1_hold_hoarding_blocked_by_per_user_limit(client: AsyncClient) -> None:
    limit = get_settings().max_active_holds_per_user
    [(uid, token)] = await make_users(1)
    venue = (await first_table(slug="palm-lagoon")).venue_id
    await admit(venue, [uid])
    codes = [
        await hold(client, token, (await first_table("palm-lagoon", i)).id)
        for i in range(limit + 3)
    ]
    assert codes[:limit] == [201] * limit and set(codes[limit:]) == {429}


async def test_D2_hold_spam_is_rate_limited(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "rate_limit_hold_per_minute", 3)
    [(uid, token)] = await make_users(1)
    table = await first_table()
    await admit(table.venue_id, [uid])
    codes = [await hold(client, token, uuid.uuid4()) for _ in range(5)]
    assert codes == [404, 404, 404, 429, 429]


async def test_D3_oversized_inputs_rejected(client: AsyncClient) -> None:
    [(_, admin)] = await make_users(1, Role.ADMIN)
    r = await client.post("/api/admin/scan", json={"payload": "T" * 10_000}, headers=bearer(admin))
    assert r.status_code == 422
    r = await client.post(
        "/api/auth/login", json={"email": "a@example.com", "password": "p" * 10_000}
    )
    assert r.status_code == 422


# ----------------------------------------------------------- Elevation of privilege


async def test_E1_user_cannot_call_admin_endpoints(client: AsyncClient) -> None:
    [(_, user)] = await make_users(1)
    for method, path in [
        ("GET", "/api/admin/stats"),
        ("GET", "/api/admin/audit"),
        ("POST", "/api/admin/scan"),
    ]:
        r = await client.request(method, path, json={"payload": "x"}, headers=bearer(user))
        assert r.status_code == 403


async def test_E2_ticket_cannot_be_used_twice_even_concurrently(client: AsyncClient) -> None:
    _, _, qr = await confirmed_ticket(client)
    [(_, admin)] = await make_users(1, Role.ADMIN)
    results = await asyncio.gather(
        *[
            client.post("/api/admin/scan", json={"payload": qr}, headers=bearer(admin))
            for _ in range(10)
        ]
    )
    assert Counter(r.json()["result"] for r in results)["valid"] == 1


async def test_E3_csrf_on_cookie_endpoints_blocked(client: AsyncClient) -> None:
    r = await client.post(
        "/api/auth/signup", json={"email": "e3@example.com", "password": "correct-horse-battery"}
    )
    client.cookies.set("t27_refresh", r.cookies["t27_refresh"])
    # A cross-site form post can send the cookie (if SameSite failed) but not the header.
    assert (await client.post("/api/auth/refresh")).status_code == 403
    assert (await client.post("/api/auth/logout")).status_code == 403


async def test_E4_cannot_pay_for_someone_elses_booking(client: AsyncClient) -> None:
    _, booking_id, _ = await held_booking(client)
    [(_, attacker)] = await make_users(1)
    r = await client.post(
        f"/api/bookings/{booking_id}/checkout", headers={**bearer(attacker), **key()}
    )
    assert r.status_code == 404


async def test_E5_websocket_from_foreign_origin_refused() -> None:
    from starlette.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect

    with TestClient(app) as tc, pytest.raises(WebSocketDisconnect) as exc:
        with tc.websocket_connect(
            "/ws/venues/marina-skyline", headers={"Origin": "https://evil.example"}
        ) as ws:
            ws.receive_text()
    assert exc.value.code == 4403


async def test_D4_database_overload_returns_503_not_500(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy.exc import TimeoutError as PoolTimeout

    from app.repositories import venues as venues_repo

    async def pool_exhausted(*_: object) -> None:
        raise PoolTimeout("QueuePool limit reached")

    monkeypatch.setattr(venues_repo, "list_all", pool_exhausted)
    r = await client.get("/api/venues")
    assert r.status_code == 503 and r.headers["retry-after"] == "2"
