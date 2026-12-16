import asyncio
import contextlib
import json

from fastapi import APIRouter, Path, WebSocket, WebSocketDisconnect
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, SessionDep
from app.core.config import get_settings
from app.core.db import SessionFactory
from app.core.errors import NotFound
from app.core.logging import get_logger
from app.core.redis import redis_client
from app.models import Venue
from app.repositories import venues as venues_repo
from app.schemas.booking import QueueStatusOut, TableState
from app.schemas.venue import TableOut, VenueOut
from app.services import bookings as booking_service
from app.services import queue
from app.services.realtime import venue_channel

router = APIRouter(prefix="/api/venues", tags=["venues"])
ws_router = APIRouter(tags=["realtime"])
log = get_logger(__name__)

Slug = Path(pattern=r"^[a-z0-9-]{1,64}$")


async def _venue_or_404(session: AsyncSession, slug: str) -> Venue:
    venue = await venues_repo.get_by_slug(session, slug)
    if venue is None:
        raise NotFound("Venue not found")
    return venue


@router.get("")
async def list_venues(session: SessionDep) -> list[VenueOut]:
    return [VenueOut.model_validate(v) for v in await venues_repo.list_all(session)]


@router.get("/{slug}")
async def get_venue(session: SessionDep, slug: str = Slug) -> VenueOut:
    return VenueOut.model_validate(await _venue_or_404(session, slug))


@router.get("/{slug}/tables")
async def list_tables(session: SessionDep, slug: str = Slug) -> list[TableOut]:
    venue = await _venue_or_404(session, slug)
    return [
        TableOut.model_validate(t) for t in await venues_repo.tables_for_venue(session, venue.id)
    ]


@router.get("/{slug}/availability")
async def availability(session: SessionDep, slug: str = Slug) -> list[TableState]:
    """Snapshot of every table's state. Clients load this first, then apply WebSocket
    updates; if the socket drops they poll this endpoint instead."""
    venue = await _venue_or_404(session, slug)
    states = await booking_service.venue_availability(session, venue.id)
    return [TableState(table_id=t, state=s) for t, s in states.items()]


@router.post("/{slug}/queue")
async def join_queue(user: CurrentUser, session: SessionDep, slug: str = Slug) -> QueueStatusOut:
    """Join (or poll) the venue's waiting room. Idempotent; call every few seconds."""
    venue = await _venue_or_404(session, slug)
    status = await queue.join_or_poll(venue.id, user.user_id)
    return QueueStatusOut(
        admitted=status.admitted, position=status.position, degraded=status.degraded
    )


@ws_router.websocket("/ws/venues/{slug}")
async def venue_updates(websocket: WebSocket, slug: str) -> None:
    """Push table state changes. Availability is public data, so no auth is needed, but
    the Origin is still checked to stop other sites from opening sockets (CSWSH)."""
    origin = websocket.headers.get("origin")
    if origin and origin not in get_settings().allowed_origins:
        await websocket.close(code=4403)
        return
    async with SessionFactory() as session:
        venue = await venues_repo.get_by_slug(session, slug)
    if venue is None:
        await websocket.close(code=4404)
        return

    await websocket.accept()
    pubsub = redis_client.pubsub()
    try:
        await pubsub.subscribe(venue_channel(venue.id))
    except Exception:
        # Redis down: tell the client to fall back to polling, then close.
        await websocket.send_text(json.dumps({"type": "degraded"}))
        await websocket.close(code=1011)
        return

    async def forward() -> None:
        async for message in pubsub.listen():
            if message["type"] == "message":
                await websocket.send_text(message["data"])

    async def wait_for_disconnect() -> None:
        with contextlib.suppress(WebSocketDisconnect):
            while True:
                await websocket.receive_text()

    tasks = [asyncio.create_task(forward()), asyncio.create_task(wait_for_disconnect())]
    try:
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        for task in done:
            if task.exception() and not isinstance(task.exception(), WebSocketDisconnect):
                log.warning("ws_closed_with_error", error=type(task.exception()).__name__)
    finally:
        with contextlib.suppress(Exception):
            await pubsub.aclose()  # type: ignore[no-untyped-call]  # untyped in redis-py
