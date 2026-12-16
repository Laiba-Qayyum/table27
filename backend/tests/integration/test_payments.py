import asyncio
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, update

from app.core.config import get_settings
from app.core.db import SessionFactory
from app.models import Booking, BookingStatus, Payment, PaymentStatus, Role, Ticket
from app.services import payments as payment_service
from app.services.payment_providers import (
    MockProvider,
    ProviderUnavailable,
    build_mock_event,
    sign_mock_payload,
)
from tests.conftest import bearer
from tests.helpers import admit, first_table, make_users

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def held_booking(client: AsyncClient, offset: int = 0) -> tuple[str, str, uuid.UUID]:
    """Create a user holding a table. Returns (token, booking_id, table_id)."""
    table = await first_table(slug="creek-lantern", offset=offset)
    [(uid, token)] = await make_users(1)
    await admit(table.venue_id, [uid])
    r = await client.post("/api/holds", json={"table_id": str(table.id)}, headers=bearer(token))
    assert r.status_code == 201, r.text
    return token, r.json()["id"], table.id


def key() -> dict[str, str]:
    return {"Idempotency-Key": uuid.uuid4().hex}


async def checkout(
    client: AsyncClient, token: str, booking_id: str, headers: dict[str, str]
) -> dict:  # type: ignore[type-arg]
    r = await client.post(
        f"/api/bookings/{booking_id}/checkout", headers={**bearer(token), **headers}
    )
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


async def send_mock_event(client: AsyncClient, event_type: str, payment_id: str) -> dict:  # type: ignore[type-arg]
    payload = build_mock_event(event_type, uuid.UUID(payment_id))
    sig = sign_mock_payload(payload, get_settings().mock_webhook_secret)
    r = await client.post("/api/webhooks/mock", content=payload, headers={"X-Mock-Signature": sig})
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


async def expire_hold(booking_id: str) -> None:
    async with SessionFactory() as s:
        await s.execute(
            update(Booking)
            .where(Booking.id == uuid.UUID(booking_id))
            .values(hold_expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
        await s.commit()


async def statuses(booking_id: str) -> tuple[BookingStatus, list[PaymentStatus]]:
    async with SessionFactory() as s:
        b = await s.get(Booking, uuid.UUID(booking_id))
        ps = (
            await s.scalars(
                select(Payment.status).where(Payment.booking_id == uuid.UUID(booking_id))
            )
        ).all()
    assert b is not None
    return b.status, list(ps)


# ------------------------------------------------------------------------- checkout


async def test_checkout_is_idempotent(client: AsyncClient) -> None:
    token, booking_id, _ = await held_booking(client)
    k = key()
    first = await checkout(client, token, booking_id, k)
    again = await checkout(client, token, booking_id, k)
    other_key = await checkout(client, token, booking_id, key())  # second tab
    assert first["id"] == again["id"] == other_key["id"]
    assert first["status"] == "pending" and first["checkout_url"].endswith(first["id"])


async def test_concurrent_checkouts_with_same_key_create_one_payment(client: AsyncClient) -> None:
    token, booking_id, _ = await held_booking(client)
    k = key()
    results = await asyncio.gather(*[checkout(client, token, booking_id, k) for _ in range(10)])
    assert len({r["id"] for r in results}) == 1


async def test_checkout_requires_valid_idempotency_key(client: AsyncClient) -> None:
    token, booking_id, _ = await held_booking(client)
    r = await client.post(f"/api/bookings/{booking_id}/checkout", headers=bearer(token))
    assert r.status_code == 422
    r = await client.post(
        f"/api/bookings/{booking_id}/checkout",
        headers={**bearer(token), "Idempotency-Key": "x' OR 1=1"},
    )
    assert r.status_code == 422


async def test_only_owner_can_checkout(client: AsyncClient) -> None:
    _, booking_id, _ = await held_booking(client)
    [(_, other)] = await make_users(1)
    r = await client.post(
        f"/api/bookings/{booking_id}/checkout", headers={**bearer(other), **key()}
    )
    assert r.status_code == 404


async def test_checkout_rejected_after_hold_expired(client: AsyncClient) -> None:
    token, booking_id, _ = await held_booking(client)
    await expire_hold(booking_id)
    r = await client.post(
        f"/api/bookings/{booking_id}/checkout", headers={**bearer(token), **key()}
    )
    assert r.status_code == 409


async def test_checkout_when_provider_down_keeps_hold(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def down(*_: object, **__: object) -> None:
        raise ProviderUnavailable("Payments are temporarily unavailable")

    monkeypatch.setattr(MockProvider, "create_checkout", down)
    token, booking_id, _ = await held_booking(client)
    r = await client.post(
        f"/api/bookings/{booking_id}/checkout", headers={**bearer(token), **key()}
    )
    assert r.status_code == 503
    assert (await statuses(booking_id)) == (BookingStatus.HELD, [])


# ------------------------------------------------------------------------- webhooks


async def test_payment_confirms_booking_and_issues_ticket(client: AsyncClient) -> None:
    token, booking_id, _ = await held_booking(client)
    payment = await checkout(client, token, booking_id, key())
    r = await client.post(f"/api/payments/{payment['id']}/mock-complete", headers=bearer(token))
    assert r.json() == {"status": "confirmed"}
    assert (await statuses(booking_id)) == (BookingStatus.CONFIRMED, [PaymentStatus.SUCCEEDED])
    ticket = (await client.get(f"/api/bookings/{booking_id}/ticket", headers=bearer(token))).json()
    assert ticket["qr_payload"].startswith("T27.") and ticket["scanned_at"] is None


async def test_duplicate_webhook_is_processed_once(client: AsyncClient) -> None:
    token, booking_id, _ = await held_booking(client)
    payment = await checkout(client, token, booking_id, key())
    payload = build_mock_event("payment_succeeded", uuid.UUID(payment["id"]))
    sig = sign_mock_payload(payload, get_settings().mock_webhook_secret)
    outcomes = []
    for _ in range(3):
        r = await client.post(
            "/api/webhooks/mock", content=payload, headers={"X-Mock-Signature": sig}
        )
        outcomes.append(r.json()["status"])
    assert outcomes == ["confirmed", "duplicate", "duplicate"]
    async with SessionFactory() as s:
        assert await s.scalar(select(func.count()).select_from(Ticket)) == 1


async def test_concurrent_duplicate_webhooks(client: AsyncClient) -> None:
    token, booking_id, _ = await held_booking(client)
    payment = await checkout(client, token, booking_id, key())
    payload = build_mock_event("payment_succeeded", uuid.UUID(payment["id"]))
    sig = sign_mock_payload(payload, get_settings().mock_webhook_secret)

    async def deliver() -> str:
        r = await client.post(
            "/api/webhooks/mock", content=payload, headers={"X-Mock-Signature": sig}
        )
        assert r.status_code == 200
        return str(r.json()["status"])

    # ON CONFLICT DO NOTHING waits for an in-flight insert of the same id, so the
    # losers report "duplicate" only after the winner has committed.
    outcomes = Counter(await asyncio.gather(*[deliver() for _ in range(10)]))
    assert outcomes == {"confirmed": 1, "duplicate": 9}
    assert (await statuses(booking_id)) == (BookingStatus.CONFIRMED, [PaymentStatus.SUCCEEDED])
    async with SessionFactory() as s:
        assert await s.scalar(select(func.count()).select_from(Ticket)) == 1


async def test_webhook_signature_required(client: AsyncClient) -> None:
    token, booking_id, _ = await held_booking(client)
    payment = await checkout(client, token, booking_id, key())
    payload = build_mock_event("payment_succeeded", uuid.UUID(payment["id"]))
    for sig in [None, "t=1,v1=deadbeef", sign_mock_payload(payload, "attacker-secret")]:
        headers = {"X-Mock-Signature": sig} if sig else {}
        r = await client.post("/api/webhooks/mock", content=payload, headers=headers)
        assert r.status_code == 400
    assert (await statuses(booking_id))[0] == BookingStatus.HELD


async def test_mock_complete_only_by_payer(client: AsyncClient) -> None:
    token, booking_id, _ = await held_booking(client)
    payment = await checkout(client, token, booking_id, key())
    [(_, other)] = await make_users(1)
    r = await client.post(f"/api/payments/{payment['id']}/mock-complete", headers=bearer(other))
    assert r.status_code == 404


async def test_stripe_webhook_disabled_in_mock_mode(client: AsyncClient) -> None:
    r = await client.post("/api/webhooks/stripe", content=b"{}", headers={"Stripe-Signature": "x"})
    assert r.status_code == 404


# ------------------------------------------------------------------- late payments


async def test_late_payment_with_table_still_free_confirms(client: AsyncClient) -> None:
    token, booking_id, _ = await held_booking(client)
    payment = await checkout(client, token, booking_id, key())
    await expire_hold(booking_id)
    assert (await send_mock_event(client, "payment_succeeded", payment["id"])) == {
        "status": "confirmed"
    }
    assert (await statuses(booking_id)) == (BookingStatus.CONFIRMED, [PaymentStatus.SUCCEEDED])


async def test_late_payment_after_table_taken_is_refunded(client: AsyncClient) -> None:
    token, booking_id, table_id = await held_booking(client)
    payment = await checkout(client, token, booking_id, key())
    await expire_hold(booking_id)

    # Someone else grabs the table after the hold lapsed.
    table = await first_table(slug="creek-lantern")
    assert table.id == table_id
    [(uid, rival)] = await make_users(1)
    await admit(table.venue_id, [uid])
    r = await client.post("/api/holds", json={"table_id": str(table_id)}, headers=bearer(rival))
    assert r.status_code == 201

    # Original payment finally lands.
    outcome = await send_mock_event(client, "payment_succeeded", payment["id"])
    assert outcome == {"status": "refund:late_payment_table_taken"}
    assert (await statuses(booking_id)) == (
        BookingStatus.REFUND_PENDING,
        [PaymentStatus.REFUND_PENDING],
    )

    async with SessionFactory() as s:
        assert await payment_service.process_pending_refunds(s, MockProvider()) == 1
    assert (await statuses(booking_id)) == (BookingStatus.REFUNDED, [PaymentStatus.REFUNDED])
    # The rival's hold is untouched.
    avail = (await client.get("/api/venues/creek-lantern/availability")).json()
    assert {"table_id": str(table_id), "state": "held"} in avail


async def test_refund_retried_while_provider_down(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    token, booking_id, _ = await held_booking(client)
    payment = await checkout(client, token, booking_id, key())
    await client.post(f"/api/bookings/{booking_id}/cancel", headers=bearer(token))
    outcome = await send_mock_event(client, "payment_succeeded", payment["id"])
    assert outcome == {"status": "refund:paid_after_cancel"}

    async def down(*_: object, **__: object) -> str:
        raise ProviderUnavailable("down")

    monkeypatch.setattr(MockProvider, "refund", down)
    async with SessionFactory() as s:
        assert await payment_service.process_pending_refunds(s, MockProvider()) == 0
    assert (await statuses(booking_id)) == (
        BookingStatus.REFUND_PENDING,
        [PaymentStatus.REFUND_PENDING],
    )

    monkeypatch.undo()
    async with SessionFactory() as s:
        assert await payment_service.process_pending_refunds(s, MockProvider()) == 1
        p = await s.get(Payment, uuid.UUID(payment["id"]))
        assert p is not None and p.refund_attempts == 2
    assert (await statuses(booking_id)) == (BookingStatus.REFUNDED, [PaymentStatus.REFUNDED])


async def test_second_payment_for_confirmed_booking_is_refunded(client: AsyncClient) -> None:
    token, booking_id, _ = await held_booking(client)
    first = await checkout(client, token, booking_id, key())
    async with SessionFactory() as s:  # a second checkout session somehow also got paid
        b = await s.get(Booking, uuid.UUID(booking_id))
        assert b is not None
        dup = Payment(
            booking_id=b.id,
            user_id=b.user_id,
            provider="mock",
            idempotency_key="dup-key-1",
            amount_cents=b.amount_cents,
            currency="aed",
            status=PaymentStatus.PENDING,
        )
        s.add(dup)
        await s.commit()
        dup_id = str(dup.id)
    assert (await send_mock_event(client, "payment_succeeded", first["id"]))[
        "status"
    ] == "confirmed"
    assert (await send_mock_event(client, "payment_succeeded", dup_id))["status"] == (
        "refund:duplicate_payment"
    )
    status, pays = await statuses(booking_id)
    assert status == BookingStatus.CONFIRMED
    assert Counter(pays) == Counter([PaymentStatus.SUCCEEDED, PaymentStatus.REFUND_PENDING])


# --------------------------------------------------------------------------- tickets


async def confirmed_ticket(client: AsyncClient) -> tuple[str, str, str]:
    token, booking_id, _ = await held_booking(client)
    payment = await checkout(client, token, booking_id, key())
    await client.post(f"/api/payments/{payment['id']}/mock-complete", headers=bearer(token))
    ticket = (await client.get(f"/api/bookings/{booking_id}/ticket", headers=bearer(token))).json()
    return token, booking_id, ticket["qr_payload"]


async def test_ticket_scans_once(client: AsyncClient) -> None:
    owner, booking_id, qr = await confirmed_ticket(client)
    [(_, admin)] = await make_users(1, Role.ADMIN)
    first = await client.post("/api/admin/scan", json={"payload": qr}, headers=bearer(admin))
    second = await client.post("/api/admin/scan", json={"payload": qr}, headers=bearer(admin))
    assert first.json()["result"] == "valid" and first.json()["table_label"]
    assert second.json()["result"] == "already_used"
    # Owner sees it was used.
    t = (await client.get(f"/api/bookings/{booking_id}/ticket", headers=bearer(owner))).json()
    assert t["scanned_at"] is not None


async def test_concurrent_scans_exactly_one_valid(client: AsyncClient) -> None:
    _, _, qr = await confirmed_ticket(client)
    [(_, admin)] = await make_users(1, Role.ADMIN)
    results = await asyncio.gather(
        *[
            client.post("/api/admin/scan", json={"payload": qr}, headers=bearer(admin))
            for _ in range(20)
        ]
    )
    counts = Counter(r.json()["result"] for r in results)
    assert counts == {"valid": 1, "already_used": 19}


async def test_scanner_rejects_forgeries_and_non_admins(client: AsyncClient) -> None:
    owner, _, qr = await confirmed_ticket(client)
    [(_, admin)] = await make_users(1, Role.ADMIN)
    r = await client.post("/api/admin/scan", json={"payload": qr}, headers=bearer(owner))
    assert r.status_code == 403
    forged = qr[:-3] + ("AAA" if not qr.endswith("AAA") else "BBB")
    r = await client.post("/api/admin/scan", json={"payload": forged}, headers=bearer(admin))
    assert r.json()["result"] == "invalid"


async def test_ticket_visible_only_to_owner_and_admin(client: AsyncClient) -> None:
    _, booking_id, _ = await confirmed_ticket(client)
    [(_, other)] = await make_users(1)
    [(_, admin)] = await make_users(1, Role.ADMIN)
    url = f"/api/bookings/{booking_id}/ticket"
    assert (await client.get(url, headers=bearer(other))).status_code == 404
    assert (await client.get(url, headers=bearer(admin))).status_code == 200


async def test_admin_endpoints_require_admin(client: AsyncClient) -> None:
    [(_, user)] = await make_users(1)
    [(_, admin)] = await make_users(1, Role.ADMIN)
    for path in ["/api/admin/stats", "/api/admin/audit"]:
        assert (await client.get(path, headers=bearer(user))).status_code == 403
        assert (await client.get(path)).status_code == 401
        assert (await client.get(path, headers=bearer(admin))).status_code == 200


async def test_booking_payments_listing_is_owner_only(client: AsyncClient) -> None:
    token, booking_id, _ = await held_booking(client)
    await checkout(client, token, booking_id, key())
    [(_, other)] = await make_users(1)
    url = f"/api/bookings/{booking_id}/payments"
    assert len((await client.get(url, headers=bearer(token))).json()) == 1
    assert (await client.get(url, headers=bearer(other))).status_code == 404
