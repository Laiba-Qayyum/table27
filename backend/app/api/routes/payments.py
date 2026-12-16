import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request

from app.api.deps import CurrentUser, SessionDep
from app.core.config import get_settings
from app.core.errors import DomainError, NotFound
from app.core.logging import get_logger
from app.core.metrics import PAYMENT_EVENTS
from app.models import Payment
from app.schemas.payment import PaymentOut, TicketOut
from app.services import bookings as booking_service
from app.services import payments as payment_service
from app.services import tickets as ticket_service
from app.services.payment_providers import (
    InvalidSignature,
    MockProvider,
    PaymentProvider,
    StripeProvider,
    build_mock_event,
    get_provider,
    sign_mock_payload,
)

router = APIRouter(prefix="/api", tags=["payments"])
log = get_logger(__name__)

IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", pattern=r"^[A-Za-z0-9_-]{8,64}$")]


class BadSignature(DomainError):
    status_code = 400
    code = "invalid_signature"


def provider_dep() -> PaymentProvider:
    return get_provider()


ProviderDep = Annotated[PaymentProvider, Depends(provider_dep)]


@router.post("/bookings/{booking_id}/checkout")
async def checkout(
    booking_id: uuid.UUID,
    user: CurrentUser,
    session: SessionDep,
    provider: ProviderDep,
    idempotency_key: IdempotencyKey,
) -> PaymentOut:
    payment = await payment_service.start_checkout(
        session, provider, user, booking_id, idempotency_key
    )
    return PaymentOut.model_validate(payment)


@router.get("/bookings/{booking_id}/payments")
async def booking_payments(
    booking_id: uuid.UUID, user: CurrentUser, session: SessionDep
) -> list[PaymentOut]:
    await booking_service.get_for_actor(session, user, booking_id)  # owner or admin
    return [
        PaymentOut.model_validate(p)
        for p in await payment_service.list_payments_for_booking(session, booking_id)
    ]


@router.get("/payments/{payment_id}")
async def get_payment(payment_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> PaymentOut:
    payment = await session.get(Payment, payment_id)
    if payment is None or payment.user_id != user.user_id:
        raise NotFound("Payment not found")
    return PaymentOut.model_validate(payment)


@router.get("/bookings/{booking_id}/ticket")
async def booking_ticket(
    booking_id: uuid.UUID, user: CurrentUser, session: SessionDep
) -> TicketOut:
    view = await ticket_service.get_for_actor(session, user, booking_id)
    return TicketOut(
        id=view.ticket.id,
        booking_id=view.ticket.booking_id,
        venue_name=view.venue_name,
        table_label=view.table_label,
        qr_payload=view.qr_payload,
        scanned_at=view.ticket.scanned_at,
    )


async def _handle_webhook(
    session: SessionDep, provider: PaymentProvider, payload: bytes, signature: str | None
) -> dict[str, str]:
    try:
        event = provider.verify_event(payload, signature or "")
    except InvalidSignature as exc:
        log.warning("webhook_signature_rejected", provider=provider.name, reason=str(exc))
        raise BadSignature("Invalid webhook signature") from exc
    outcome = await payment_service.process_event(session, provider.name, event)
    log.info("webhook_processed", provider=provider.name, event_id=event.id, outcome=outcome)
    PAYMENT_EVENTS.labels(outcome).inc()
    return {"status": outcome}


@router.post("/webhooks/stripe", include_in_schema=False)
async def stripe_webhook(
    request: Request,
    session: SessionDep,
    stripe_signature: Annotated[str | None, Header(alias="Stripe-Signature")] = None,
) -> dict[str, str]:
    if get_settings().payment_provider != "stripe":
        raise NotFound("Not found")
    return await _handle_webhook(session, StripeProvider(), await request.body(), stripe_signature)


@router.post("/webhooks/mock", include_in_schema=False)
async def mock_webhook(
    request: Request,
    session: SessionDep,
    signature: Annotated[str | None, Header(alias="X-Mock-Signature")] = None,
) -> dict[str, str]:
    if get_settings().payment_provider != "mock":
        raise NotFound("Not found")
    return await _handle_webhook(session, MockProvider(), await request.body(), signature)


@router.post("/payments/{payment_id}/mock-complete")
async def mock_complete(
    payment_id: uuid.UUID, user: CurrentUser, session: SessionDep
) -> dict[str, str]:
    """Stand-in for paying on Stripe's hosted page. Builds and signs the same kind of event
    a real provider would send, then feeds it through the normal webhook path."""
    settings = get_settings()
    if settings.payment_provider != "mock":
        raise NotFound("Not found")
    payment = await session.get(Payment, payment_id)
    if payment is None or payment.user_id != user.user_id:
        raise NotFound("Payment not found")
    await session.rollback()
    payload = build_mock_event("payment_succeeded", payment_id)
    signature = sign_mock_payload(payload, settings.mock_webhook_secret)
    return await _handle_webhook(session, MockProvider(), payload, signature)
