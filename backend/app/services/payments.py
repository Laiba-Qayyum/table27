"""Checkout, webhook processing and refunds.

Idempotency, at three levels:
- Checkout: (user_id, Idempotency-Key) is unique, so a retried request returns the
  same payment; a second checkout for the same booking reuses the pending one.
- Webhooks: the provider's event id is inserted into `webhook_events` in the same
  transaction as the event's effects. A redelivery hits the primary key and is skipped.
- Provider calls: Stripe idempotency keys derive from our payment id, so a retried
  refund can never refund twice.

Lock order on the payment path is table -> booking -> payment, consistent with holds.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import Conflict, NotFound
from app.core.logging import get_logger
from app.core.security import AccessClaims
from app.models import Booking, BookingStatus, Payment, PaymentStatus, WebhookEvent
from app.repositories import bookings as bookings_repo
from app.repositories import venues as venues_repo
from app.services import audit, realtime, tickets
from app.services.booking_state import transition
from app.services.bookings import now_utc
from app.services.payment_providers import PaymentProvider, ProviderEvent, ProviderUnavailable

log = get_logger(__name__)


# ----------------------------------------------------------------------------- checkout


async def _payment_by_key(session: AsyncSession, user_id: uuid.UUID, key: str) -> Payment | None:
    payment: Payment | None = await session.scalar(
        select(Payment).where(Payment.user_id == user_id, Payment.idempotency_key == key)
    )
    return payment


async def start_checkout(
    session: AsyncSession,
    provider: PaymentProvider,
    actor: AccessClaims,
    booking_id: uuid.UUID,
    idempotency_key: str,
) -> Payment:
    if existing := await _payment_by_key(session, actor.user_id, idempotency_key):
        if existing.booking_id != booking_id:
            raise Conflict("Idempotency-Key was already used for a different booking")
        return existing

    booking = await bookings_repo.get(session, booking_id)
    if booking is None or booking.user_id != actor.user_id:  # only the owner can pay
        raise NotFound("Booking not found")
    if booking.status != BookingStatus.HELD or booking.hold_expires_at <= now_utc():
        raise Conflict("This hold has expired. Please pick a table again.")

    pending: Payment | None = await session.scalar(
        select(Payment).where(
            Payment.booking_id == booking_id, Payment.status == PaymentStatus.PENDING
        )
    )
    if pending is not None:  # e.g. a second browser tab
        return pending

    settings = get_settings()
    payment = Payment(
        id=uuid.uuid4(),
        booking_id=booking.id,
        user_id=actor.user_id,
        provider=provider.name,
        idempotency_key=idempotency_key,
        amount_cents=booking.amount_cents,
        currency=settings.currency,
        status=PaymentStatus.PENDING,
    )
    session.add(payment)
    try:
        await session.flush()
    except IntegrityError:  # concurrent retry with the same key won the insert
        await session.rollback()
        winner = await _payment_by_key(session, actor.user_id, idempotency_key)
        assert winner is not None
        return winner

    # If the provider is down we fail this request with 503 and keep the hold, so the
    # user can retry until it expires.
    checkout = await provider.create_checkout(
        payment.id, payment.amount_cents, payment.currency, "Table27 NYE table"
    )
    payment.checkout_ref, payment.checkout_url = checkout.ref, checkout.url
    audit.record(
        session,
        "payment.checkout",
        actor_id=actor.user_id,
        entity_type="payment",
        entity_id=payment.id,
        booking_id=str(booking.id),
    )
    await session.commit()
    return payment


# ----------------------------------------------------------------------------- webhooks


async def process_event(session: AsyncSession, provider_name: str, event: ProviderEvent) -> str:
    """Apply a verified provider event exactly once. Returns a short outcome label."""
    inserted = await session.execute(
        insert(WebhookEvent)
        .values(id=event.id, provider=provider_name, type=event.type)
        .on_conflict_do_nothing(index_elements=["id"])
        .returning(WebhookEvent.id)
    )
    if inserted.scalar() is None:
        await session.rollback()
        return "duplicate"

    if event.type == "ignored" or event.payment_id is None:
        await session.commit()
        return "ignored"

    if event.type == "checkout_expired":
        outcome = await _checkout_expired(session, event.payment_id)
    elif event.type == "payment_succeeded":
        outcome = await _payment_succeeded(session, event.payment_id, event.payment_ref)
    else:
        outcome = "ignored"
    await session.commit()
    return outcome


async def _checkout_expired(session: AsyncSession, payment_id: uuid.UUID) -> str:
    payment = await _lock_payment(session, payment_id)
    if payment is None or payment.status != PaymentStatus.PENDING:
        return "noop"
    payment.status = PaymentStatus.FAILED
    return "checkout_expired"


async def _lock_payment(session: AsyncSession, payment_id: uuid.UUID) -> Payment | None:
    payment: Payment | None = await session.scalar(
        select(Payment)
        .where(Payment.id == payment_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return payment


async def _payment_succeeded(
    session: AsyncSession, payment_id: uuid.UUID, payment_ref: str | None
) -> str:
    payment = await session.get(Payment, payment_id)
    if payment is None:
        log.error("webhook_unknown_payment", payment_id=str(payment_id))
        return "unknown_payment"
    booking = await bookings_repo.get(session, payment.booking_id)
    assert booking is not None

    # Lock order: table -> booking -> payment.
    await venues_repo.lock_table(session, booking.table_id)
    booking = await bookings_repo.lock(session, booking.id)
    payment = await _lock_payment(session, payment_id)
    assert booking is not None and payment is not None

    if payment.status != PaymentStatus.PENDING and payment.status != PaymentStatus.FAILED:
        return "noop"  # already handled via another path
    payment.payment_ref = payment_ref

    if booking.status == BookingStatus.HELD and booking.hold_expires_at <= now_utc():
        transition(booking, BookingStatus.EXPIRED)

    if booking.status == BookingStatus.CONFIRMED:
        # Paid twice (e.g. two tabs). Keep the booking, return the extra money.
        return _schedule_refund(session, payment, booking, reason="duplicate_payment")

    if booking.status in (BookingStatus.HELD, BookingStatus.EXPIRED):
        current = await bookings_repo.active_for_table(session, booking.table_id)
        if current is None or current.id == booking.id:
            transition(booking, BookingStatus.CONFIRMED)
            payment.status = PaymentStatus.SUCCEEDED
            await session.flush()
            await tickets.issue(session, booking)
            audit.record(
                session,
                "booking.confirmed",
                actor_id=booking.user_id,
                entity_type="booking",
                entity_id=booking.id,
                late=booking.hold_expires_at <= now_utc(),
            )
            await _publish(session, booking, "booked")
            return "confirmed"
        # Paid after the hold expired and someone else now has the table.
        transition(booking, BookingStatus.REFUND_PENDING)
        return _schedule_refund(session, payment, booking, reason="late_payment_table_taken")

    if booking.status == BookingStatus.CANCELLED:
        transition(booking, BookingStatus.REFUND_PENDING)
        return _schedule_refund(session, payment, booking, reason="paid_after_cancel")

    return _schedule_refund(session, payment, booking, reason=f"unexpected_{booking.status}")


def _schedule_refund(session: AsyncSession, payment: Payment, booking: Booking, reason: str) -> str:
    payment.status = PaymentStatus.REFUND_PENDING
    audit.record(
        session,
        "payment.refund_scheduled",
        actor_id=booking.user_id,
        entity_type="payment",
        entity_id=payment.id,
        reason=reason,
    )
    log.warning("refund_scheduled", payment_id=str(payment.id), reason=reason)
    return f"refund:{reason}"


async def _publish(session: AsyncSession, booking: Booking, state: str) -> None:
    table = await venues_repo.get_table(session, booking.table_id)
    if table:
        await realtime.publish_table_state(table.venue_id, table.id, state)


# ----------------------------------------------------------------------------- refunds


async def process_pending_refunds(
    session: AsyncSession, provider: PaymentProvider, batch_size: int = 50
) -> int:
    """Run by the worker. If the provider is down, payments stay REFUND_PENDING and are
    retried on the next run; the provider-side idempotency key makes retries safe.

    Locks booking -> payment (same order as the webhook path) and commits per payment,
    so one failing refund never blocks the others.
    """
    candidates = (
        await session.execute(
            select(Payment.id, Payment.booking_id)
            .where(Payment.status == PaymentStatus.REFUND_PENDING)
            .order_by(Payment.updated_at)
            .limit(batch_size)
        )
    ).all()
    await session.rollback()

    refunded = 0
    for payment_id, booking_id in candidates:
        booking = await bookings_repo.lock(session, booking_id)
        payment = await _lock_payment(session, payment_id)
        if booking is None or payment is None or payment.status != PaymentStatus.REFUND_PENDING:
            await session.rollback()  # another worker got there first
            continue
        payment.refund_attempts += 1
        try:
            payment.refund_ref = await provider.refund(payment.id, payment.payment_ref or "")
        except ProviderUnavailable:
            log.warning(
                "refund_retry_later", payment_id=str(payment.id), attempts=payment.refund_attempts
            )
            await session.commit()  # keep the attempt count
            continue
        payment.status = PaymentStatus.REFUNDED
        if booking.status == BookingStatus.REFUND_PENDING:
            transition(booking, BookingStatus.REFUNDED)
        audit.record(session, "payment.refunded", entity_type="payment", entity_id=payment.id)
        await session.commit()
        refunded += 1
    return refunded


async def list_payments_for_booking(session: AsyncSession, booking_id: uuid.UUID) -> list[Payment]:
    rows = await session.scalars(
        select(Payment).where(Payment.booking_id == booking_id).order_by(Payment.created_at)
    )
    return list(rows.all())
