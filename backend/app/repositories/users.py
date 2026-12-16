import uuid
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import RefreshToken, Role, User


async def get_by_email(session: AsyncSession, email: str) -> User | None:
    user: User | None = await session.scalar(select(User).where(User.email == email))
    return user


async def get_by_id(session: AsyncSession, user_id: uuid.UUID) -> User | None:
    user: User | None = await session.get(User, user_id)
    return user


async def lock_by_id(session: AsyncSession, user_id: uuid.UUID) -> User | None:
    """SELECT ... FOR UPDATE: serialises concurrent hold attempts by the same user."""
    user: User | None = await session.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return user


def add(session: AsyncSession, email: str, password_hash: str, role: Role = Role.USER) -> User:
    user = User(id=uuid.uuid4(), email=email, password_hash=password_hash, role=role)
    session.add(user)
    return user


def add_refresh_token(
    session: AsyncSession, user_id: uuid.UUID, token_hash: str, expires_at: datetime
) -> None:
    session.add(
        RefreshToken(id=uuid.uuid4(), user_id=user_id, token_hash=token_hash, expires_at=expires_at)
    )


async def get_refresh_token_for_update(
    session: AsyncSession, token_hash: str
) -> RefreshToken | None:
    token: RefreshToken | None = await session.scalar(
        select(RefreshToken)
        .where(RefreshToken.token_hash == token_hash)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return token


async def revoke_all_refresh_tokens(
    session: AsyncSession, user_id: uuid.UUID, now: datetime
) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
