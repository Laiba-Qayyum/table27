from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Values that are only acceptable for local development. The app refuses to
# boot with any of them when ENVIRONMENT=production.
DEV_ONLY_SECRETS = frozenset(
    {
        "dev-only-jwt-secret-change-me-32-bytes-min",
        "dev-only-ticket-secret-change-me-32-bytes-min",
        "dev-only-mock-webhook-secret-32-bytes-min",
    }
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"

    database_url: str = "postgresql+asyncpg://table27:table27@postgres:5432/table27"
    # Per uvicorn worker process. 4 workers x (10 + 5) = 60 connections, under Postgres's
    # default max_connections=100 with room for the Celery worker and migrations.
    db_pool_size: int = 10
    db_max_overflow: int = 5
    # Wait at most this long for a pooled connection, then shed load with 503.
    db_pool_timeout_seconds: float = 5.0
    redis_url: str = "redis://redis:6379/0"

    jwt_secret: str = Field(default="dev-only-jwt-secret-change-me-32-bytes-min", min_length=32)
    jwt_issuer: str = "table27"
    access_token_ttl_seconds: int = 600  # 10 minutes
    refresh_token_ttl_seconds: int = 60 * 60 * 24 * 7
    cookie_secure: bool = False  # True behind HTTPS
    allowed_origins: list[str] = ["http://localhost:8080"]

    ticket_hmac_secret: str = Field(
        default="dev-only-ticket-secret-change-me-32-bytes-min", min_length=32
    )

    hold_ttl_seconds: int = 300
    max_active_holds_per_user: int = 2

    queue_max_active: int = 200
    queue_admission_ttl_seconds: int = 900

    payment_provider: Literal["mock", "stripe"] = "mock"
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    mock_webhook_secret: str = Field(
        default="dev-only-mock-webhook-secret-32-bytes-min", min_length=32
    )  # rejected in prod
    public_base_url: str = "http://localhost:8080"
    currency: str = "aed"

    turnstile_site_key: str = ""  # public
    turnstile_secret_key: str = ""  # empty = verification disabled (dev/test only)

    rate_limit_auth_per_minute: int = 10
    rate_limit_hold_per_minute: int = 20

    @model_validator(mode="after")
    def _check_production(self) -> "Settings":
        if self.environment == "production":
            used = {self.jwt_secret, self.ticket_hmac_secret, self.mock_webhook_secret}
            if used & DEV_ONLY_SECRETS:
                raise ValueError("dev-only secrets must not be used in production")
            if not self.cookie_secure:
                raise ValueError("COOKIE_SECURE must be true in production")
            if not self.turnstile_secret_key:
                raise ValueError("TURNSTILE_SECRET_KEY is required in production")
        if self.payment_provider == "stripe" and not (
            self.stripe_secret_key and self.stripe_webhook_secret
        ):
            raise ValueError("Stripe provider needs STRIPE_SECRET_KEY and STRIPE_WEBHOOK_SECRET")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
