"""Payment provider adapters behind one small interface.

`MockProvider` mirrors Stripe's behaviour closely (signed webhooks with timestamp, a
checkout that outlives the 5-minute hold, idempotent refunds), so every payment code path
is exercised without real keys. `StripeProvider` is used when PAYMENT_PROVIDER=stripe.
"""

import asyncio
import hashlib
import hmac
import json
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

import stripe

from app.core.config import get_settings
from app.core.errors import ServiceUnavailable

CHECKOUT_TTL = timedelta(minutes=30)  # Stripe's minimum; deliberately longer than a hold
SIGNATURE_TOLERANCE_SECONDS = 300


class InvalidSignature(Exception):
    pass


class ProviderUnavailable(ServiceUnavailable):
    code = "payment_provider_unavailable"


@dataclass(frozen=True)
class Checkout:
    ref: str
    url: str


@dataclass(frozen=True)
class ProviderEvent:
    """Provider-neutral view of a verified webhook event."""

    id: str
    type: str  # "payment_succeeded" | "checkout_expired" | "ignored"
    payment_id: uuid.UUID | None
    payment_ref: str | None


class PaymentProvider(Protocol):
    name: str

    async def create_checkout(
        self, payment_id: uuid.UUID, amount_cents: int, currency: str, description: str
    ) -> Checkout: ...

    async def refund(self, payment_id: uuid.UUID, payment_ref: str) -> str: ...

    def verify_event(self, payload: bytes, signature: str) -> ProviderEvent: ...


# --------------------------------------------------------------------------- mock


def sign_mock_payload(payload: bytes, secret: str, timestamp: int | None = None) -> str:
    ts = timestamp if timestamp is not None else int(time.time())
    mac = hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
    return f"t={ts},v1={mac}"


class MockProvider:
    name = "mock"

    async def create_checkout(
        self, payment_id: uuid.UUID, amount_cents: int, currency: str, description: str
    ) -> Checkout:
        base = get_settings().public_base_url
        return Checkout(ref=f"mock_cs_{payment_id.hex}", url=f"{base}/pay/mock/{payment_id}")

    async def refund(self, payment_id: uuid.UUID, payment_ref: str) -> str:
        return f"mock_re_{payment_id.hex}"

    def verify_event(self, payload: bytes, signature: str) -> ProviderEvent:
        secret = get_settings().mock_webhook_secret
        try:
            parts = dict(p.split("=", 1) for p in signature.split(","))
            ts = int(parts["t"])
            expected = sign_mock_payload(payload, secret, ts).split("v1=")[1]
            valid = hmac.compare_digest(expected, parts["v1"])
        except (ValueError, KeyError) as exc:
            raise InvalidSignature("malformed signature") from exc
        if not valid:
            raise InvalidSignature("bad signature")
        if abs(time.time() - ts) > SIGNATURE_TOLERANCE_SECONDS:
            raise InvalidSignature("timestamp outside tolerance (replay?)")
        event: dict[str, Any] = json.loads(payload)
        data = event.get("data", {})
        return ProviderEvent(
            id=str(event["id"]),
            type=str(event["type"]),
            payment_id=uuid.UUID(data["payment_id"]) if data.get("payment_id") else None,
            payment_ref=data.get("payment_ref"),
        )


def build_mock_event(event_type: str, payment_id: uuid.UUID) -> bytes:
    return json.dumps(
        {
            "id": f"evt_mock_{uuid.uuid4().hex}",
            "type": event_type,
            "data": {"payment_id": str(payment_id), "payment_ref": f"mock_pi_{payment_id.hex}"},
        }
    ).encode()


# --------------------------------------------------------------------------- stripe


class StripeProvider:
    name = "stripe"

    def __init__(self) -> None:
        self._settings = get_settings()
        stripe.api_key = self._settings.stripe_secret_key
        stripe.max_network_retries = 2

    async def create_checkout(
        self, payment_id: uuid.UUID, amount_cents: int, currency: str, description: str
    ) -> Checkout:
        base = self._settings.public_base_url

        def call() -> Any:
            return stripe.checkout.Session.create(
                mode="payment",
                line_items=[
                    {
                        "quantity": 1,
                        "price_data": {
                            "currency": currency,
                            "unit_amount": amount_cents,
                            "product_data": {"name": description},
                        },
                    }
                ],
                client_reference_id=str(payment_id),
                metadata={"payment_id": str(payment_id)},
                success_url=f"{base}/bookings?paid={payment_id}",
                cancel_url=f"{base}/bookings",
                expires_at=int((datetime.now(UTC) + CHECKOUT_TTL).timestamp()),
                idempotency_key=f"checkout-{payment_id}",
            )

        try:
            session = await asyncio.to_thread(call)
        except stripe.StripeError as exc:
            raise ProviderUnavailable("Payments are temporarily unavailable") from exc
        return Checkout(ref=session.id, url=session.url)

    async def refund(self, payment_id: uuid.UUID, payment_ref: str) -> str:
        def call() -> Any:
            return stripe.Refund.create(
                payment_intent=payment_ref, idempotency_key=f"refund-{payment_id}"
            )

        try:
            refund = await asyncio.to_thread(call)
        except stripe.StripeError as exc:
            raise ProviderUnavailable("Refund failed, will retry") from exc
        return str(refund.id)

    def verify_event(self, payload: bytes, signature: str) -> ProviderEvent:
        try:
            event = stripe.Webhook.construct_event(  # type: ignore[no-untyped-call]
                payload, signature, self._settings.stripe_webhook_secret
            )
        except (ValueError, stripe.SignatureVerificationError) as exc:
            raise InvalidSignature(str(exc)) from exc
        obj = event["data"]["object"]
        metadata = obj.get("metadata") or {}
        payment_id = uuid.UUID(metadata["payment_id"]) if metadata.get("payment_id") else None
        if event["type"] == "checkout.session.completed" and obj.get("payment_status") == "paid":
            kind = "payment_succeeded"
        elif event["type"] == "checkout.session.expired":
            kind = "checkout_expired"
        else:
            kind = "ignored"
        return ProviderEvent(
            id=event["id"], type=kind, payment_id=payment_id, payment_ref=obj.get("payment_intent")
        )


def get_provider() -> PaymentProvider:
    if get_settings().payment_provider == "stripe":
        return StripeProvider()
    return MockProvider()
