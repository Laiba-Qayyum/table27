import json
import time
import uuid

import pytest

from app.core.config import get_settings
from app.services import tickets
from app.services.payment_providers import (
    InvalidSignature,
    MockProvider,
    build_mock_event,
    sign_mock_payload,
)


def test_ticket_roundtrip() -> None:
    tid = uuid.uuid4()
    assert tickets.verify(tickets.sign(tid)) == tid


@pytest.mark.parametrize(
    "mangle",
    [
        lambda p: p[:-2] + ("AA" if not p.endswith("AA") else "BB"),  # tag edited
        lambda p: p.replace("T27.", "T28."),  # wrong prefix
        lambda p: p + ".extra",
        lambda p: "",
        lambda p: "T27.not-base64!.x",
    ],
)
def test_tampered_ticket_rejected(mangle: object) -> None:
    payload = tickets.sign(uuid.uuid4())
    assert tickets.verify(mangle(payload)) is None  # type: ignore[operator]


def test_ticket_id_swap_rejected() -> None:
    """Attaching a valid tag to a different ticket id must fail."""
    a, b = tickets.sign(uuid.uuid4()), tickets.sign(uuid.uuid4())
    forged = ".".join([*b.split(".")[:2], a.split(".")[2]])
    assert tickets.verify(forged) is None


def test_ticket_signed_with_other_key_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    tid = uuid.uuid4()
    monkeypatch.setattr(
        get_settings(), "ticket_hmac_secret", "attacker-key-00000000000000000000000000"
    )
    forged = tickets.sign(tid)
    monkeypatch.undo()
    assert tickets.verify(forged) is None


def test_mock_webhook_signature() -> None:
    secret = get_settings().mock_webhook_secret
    payload = build_mock_event("payment_succeeded", uuid.uuid4())
    event = MockProvider().verify_event(payload, sign_mock_payload(payload, secret))
    assert event.type == "payment_succeeded"

    with pytest.raises(InvalidSignature):
        MockProvider().verify_event(payload, sign_mock_payload(payload, "wrong-secret"))
    tampered = json.dumps({**json.loads(payload), "type": "checkout_expired"}).encode()
    with pytest.raises(InvalidSignature):
        MockProvider().verify_event(tampered, sign_mock_payload(payload, secret))
    old = sign_mock_payload(payload, secret, int(time.time()) - 3600)
    with pytest.raises(InvalidSignature, match="tolerance"):
        MockProvider().verify_event(payload, old)
    with pytest.raises(InvalidSignature):
        MockProvider().verify_event(payload, "garbage")
