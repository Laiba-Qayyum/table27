"""Signup, login, refresh-token rotation and logout."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import security
from app.core.config import get_settings
from app.core.errors import Conflict, Unauthorized
from app.models import User
from app.repositories import users as users_repo
from app.services import audit


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str  # raw value, only ever sent in an httpOnly cookie
    user: User


def normalise_email(email: str) -> str:
    return email.strip().lower()


async def _issue_tokens(session: AsyncSession, user: User) -> TokenPair:
    raw, hashed = security.new_refresh_token()
    expires = datetime.now(UTC) + timedelta(seconds=get_settings().refresh_token_ttl_seconds)
    users_repo.add_refresh_token(session, user.id, hashed, expires)
    return TokenPair(security.create_access_token(user.id, user.role.value), raw, user)


async def signup(session: AsyncSession, email: str, password: str) -> TokenPair:
    email = normalise_email(email)
    user = users_repo.add(session, email, await security.hash_password_async(password))
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise Conflict("An account with this email already exists") from exc
    audit.record(session, "auth.signup", actor_id=user.id, entity_type="user", entity_id=user.id)
    tokens = await _issue_tokens(session, user)
    await session.commit()
    return tokens


async def login(session: AsyncSession, email: str, password: str) -> TokenPair:
    user = await users_repo.get_by_email(session, normalise_email(email))
    # verify_password always runs Argon2, so response time doesn't reveal whether the email exists.
    password_ok = await security.verify_password_async(
        user.password_hash if user else None, password
    )
    if not password_ok or not user:
        # Log only the domain: enough to spot credential stuffing, without storing typed emails.
        audit.record(session, "auth.login_failed", email_domain=email.rpartition("@")[2])
        await session.commit()
        raise Unauthorized("Invalid email or password")
    if security.needs_rehash(user.password_hash):
        user.password_hash = await security.hash_password_async(password)
    audit.record(session, "auth.login", actor_id=user.id, entity_type="user", entity_id=user.id)
    tokens = await _issue_tokens(session, user)
    await session.commit()
    return tokens


async def refresh(session: AsyncSession, raw_refresh_token: str) -> TokenPair:
    """Rotate: the presented token is revoked and a new pair issued.

    Presenting an already-revoked token means it was stolen or replayed, so every
    session of that user is revoked (refresh-token reuse detection).
    """
    now = datetime.now(UTC)
    token = await users_repo.get_refresh_token_for_update(
        session, security.hash_refresh_token(raw_refresh_token)
    )
    if token is None or token.expires_at <= now:
        raise Unauthorized("Session expired, please log in again")
    if token.revoked_at is not None:
        await users_repo.revoke_all_refresh_tokens(session, token.user_id, now)
        audit.record(session, "auth.refresh_reuse_detected", actor_id=token.user_id)
        await session.commit()
        raise Unauthorized("Session expired, please log in again")

    user = await users_repo.get_by_id(session, token.user_id)
    if user is None:
        raise Unauthorized("Session expired, please log in again")
    token.revoked_at = now
    tokens = await _issue_tokens(session, user)
    await session.commit()
    return tokens


async def logout(session: AsyncSession, raw_refresh_token: str | None) -> None:
    if not raw_refresh_token:
        return
    token = await users_repo.get_refresh_token_for_update(
        session, security.hash_refresh_token(raw_refresh_token)
    )
    if token and token.revoked_at is None:
        token.revoked_at = datetime.now(UTC)
        audit.record(session, "auth.logout", actor_id=token.user_id)
    await session.commit()
