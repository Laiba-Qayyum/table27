"""Shared FastAPI dependencies: DB session, authentication, role checks, CSRF."""

from typing import Annotated

from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_session
from app.core.errors import Forbidden, Unauthorized
from app.core.security import AccessClaims, decode_access_token
from app.models import Role

SessionDep = Annotated[AsyncSession, Depends(get_session)]

_bearer = HTTPBearer(auto_error=False)


async def current_user(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> AccessClaims:
    """Access tokens travel in the Authorization header (never in cookies), so normal
    API calls are not exposed to CSRF."""
    claims = decode_access_token(creds.credentials) if creds else None
    if claims is None:
        raise Unauthorized("Not authenticated")
    return claims


async def admin_user(claims: Annotated[AccessClaims, Depends(current_user)]) -> AccessClaims:
    if claims.role != Role.ADMIN.value:
        raise Forbidden("Admin only")
    return claims


CurrentUser = Annotated[AccessClaims, Depends(current_user)]
AdminUser = Annotated[AccessClaims, Depends(admin_user)]


async def csrf_protect(
    request: Request, x_requested_with: Annotated[str | None, Header()] = None
) -> None:
    """For the cookie-authenticated endpoints (refresh, logout).

    Three layers: the cookie is SameSite=Strict; a custom header is required (a cross-site
    form cannot set it, and a cross-site fetch with it triggers a CORS preflight we never
    approve); and the Origin, when present, must be ours.
    """
    if x_requested_with != "table27":
        raise Forbidden("Missing CSRF header")
    origin = request.headers.get("origin")
    if origin and origin not in get_settings().allowed_origins:
        raise Forbidden("Cross-origin request rejected")
