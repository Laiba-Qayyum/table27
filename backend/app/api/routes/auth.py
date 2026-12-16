from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Response, status

from app.api.deps import CurrentUser, SessionDep, csrf_protect
from app.core.config import get_settings
from app.core.context import client_ip_var
from app.core.errors import NotFound, Unauthorized
from app.repositories import users as users_repo
from app.schemas.auth import AuthResponse, Credentials, UserOut
from app.services import auth as auth_service
from app.services import rate_limit, turnstile
from app.services.auth import TokenPair

router = APIRouter(prefix="/api/auth", tags=["auth"])

REFRESH_COOKIE = "t27_refresh"
REFRESH_PATH = "/api/auth"  # cookie is only sent to refresh/logout, never to other endpoints


def _respond(response: Response, tokens: TokenPair) -> AuthResponse:
    settings = get_settings()
    response.set_cookie(
        REFRESH_COOKIE,
        tokens.refresh_token,
        max_age=settings.refresh_token_ttl_seconds,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path=REFRESH_PATH,
    )
    response.headers["Cache-Control"] = "no-store"
    return AuthResponse(
        access_token=tokens.access_token,
        expires_in=settings.access_token_ttl_seconds,
        user=UserOut.model_validate(tokens.user),
    )


async def _guard(bucket: str, body: Credentials) -> None:
    """Rate limit per IP and per target email (stops both spraying and focused guessing),
    then the human check. Both fail closed if their backing service is down."""
    limit = get_settings().rate_limit_auth_per_minute
    ip = client_ip_var.get() or "unknown"
    await rate_limit.check(f"{bucket}:ip", ip, limit, fail_closed=True)
    await rate_limit.check(f"{bucket}:email", body.email.lower(), limit, fail_closed=True)
    await turnstile.verify(body.turnstile_token, ip)


@router.post("/signup", status_code=status.HTTP_201_CREATED)
async def signup(body: Credentials, session: SessionDep, response: Response) -> AuthResponse:
    await _guard("signup", body)
    return _respond(response, await auth_service.signup(session, body.email, body.password))


@router.post("/login")
async def login(body: Credentials, session: SessionDep, response: Response) -> AuthResponse:
    await _guard("login", body)
    return _respond(response, await auth_service.login(session, body.email, body.password))


@router.post("/refresh", dependencies=[Depends(csrf_protect)])
async def refresh(
    session: SessionDep,
    response: Response,
    t27_refresh: Annotated[str | None, Cookie()] = None,
) -> AuthResponse:
    if not t27_refresh:
        raise Unauthorized("No session")
    return _respond(response, await auth_service.refresh(session, t27_refresh))


@router.post(
    "/logout", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(csrf_protect)]
)
async def logout(
    session: SessionDep, response: Response, t27_refresh: Annotated[str | None, Cookie()] = None
) -> None:
    await auth_service.logout(session, t27_refresh)
    response.delete_cookie(REFRESH_COOKIE, path=REFRESH_PATH)


@router.get("/me")
async def me(claims: CurrentUser, session: SessionDep) -> UserOut:
    user = await users_repo.get_by_id(session, claims.user_id)
    if user is None:
        raise NotFound("User not found")
    return UserOut.model_validate(user)
