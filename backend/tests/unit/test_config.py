import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_production_refuses_dev_secrets() -> None:
    with pytest.raises(ValidationError, match="dev-only secrets"):
        Settings(environment="production", cookie_secure=True, turnstile_secret_key="x")


def test_production_accepts_real_secrets() -> None:
    s = Settings(
        environment="production",
        cookie_secure=True,
        turnstile_secret_key="x",
        jwt_secret="a" * 40,
        ticket_hmac_secret="b" * 40,
        mock_webhook_secret="c" * 40,
    )
    assert s.environment == "production"


def test_stripe_requires_keys() -> None:
    with pytest.raises(ValidationError, match="Stripe provider"):
        Settings(payment_provider="stripe")
