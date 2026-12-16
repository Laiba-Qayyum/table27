"""Single-use QR tickets.

QR payload: "T27.<ticket id, base64url>.<HMAC-SHA256 tag, base64url, 128 bits>".
The HMAC proves we issued it (a forged or edited code fails verification without a DB
lookup); the conditional UPDATE makes each ticket scannable exactly once, even if two
door scanners read it at the same instant.
"""

import base64
import hashlib
import hmac
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import NotFound
from app.core.security import AccessClaims
from app.models import Booking, BookingStatus, Role, Ticket, Venue, VenueTable
from app.services import audit

PREFIX = "T27"
_TAG_BYTES = 16


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _tag(ticket_id: uuid.UUID) -> bytes:
    key = get_settings().ticket_hmac_secret.encode()
    return hmac.new(key, b"t27-ticket-v1:" + ticket_id.bytes, hashlib.sha256).digest()[:_TAG_BYTES]


def sign(ticket_id: uuid.UUID) -> str:
    return f"{PREFIX}.{_b64(ticket_id.bytes)}.{_b64(_tag(ticket_id))}"


def verify(payload: str) -> uuid.UUID | None:
    """Return the ticket id if the payload is authentic, else None. Constant-time compare."""
    try:
        prefix, raw_id, raw_tag = payload.strip().split(".")
        if prefix != PREFIX:
            return None
        ticket_id = uuid.UUID(bytes=_unb64(raw_id))
        tag = _unb64(raw_tag)
    except (ValueError, TypeError):
        return None
    return ticket_id if hmac.compare_digest(tag, _tag(ticket_id)) else None


async def issue(session: AsyncSession, booking: Booking) -> Ticket:
    ticket = Ticket(id=uuid.uuid4(), booking_id=booking.id, user_id=booking.user_id)
    session.add(ticket)
    await session.flush()
    audit.record(
        session,
        "ticket.issued",
        actor_id=booking.user_id,
        entity_type="ticket",
        entity_id=ticket.id,
    )
    return ticket


@dataclass(frozen=True)
class TicketView:
    ticket: Ticket
    venue_name: str
    table_label: str
    qr_payload: str


async def get_for_actor(
    session: AsyncSession, actor: AccessClaims, booking_id: uuid.UUID
) -> TicketView:
    row = (
        await session.execute(
            select(Ticket, Venue.name, VenueTable.label)
            .join(Booking, Booking.id == Ticket.booking_id)
            .join(VenueTable, VenueTable.id == Booking.table_id)
            .join(Venue, Venue.id == VenueTable.venue_id)
            .where(Ticket.booking_id == booking_id)
        )
    ).one_or_none()
    if row is None or (row[0].user_id != actor.user_id and actor.role != Role.ADMIN.value):
        raise NotFound("Ticket not found")
    ticket, venue_name, label = row
    return TicketView(ticket, venue_name, label, sign(ticket.id))


ScanResult = Literal["valid", "already_used", "invalid"]


@dataclass(frozen=True)
class ScanOutcome:
    result: ScanResult
    venue_name: str | None = None
    table_label: str | None = None
    scanned_at: datetime | None = None


async def scan(session: AsyncSession, admin: AccessClaims, payload: str) -> ScanOutcome:
    ticket_id = verify(payload)
    if ticket_id is None:
        audit.record(session, "ticket.scan_invalid", actor_id=admin.user_id)
        await session.commit()
        return ScanOutcome("invalid")

    # Atomic check-and-set: only one concurrent scan can flip scanned_at from NULL.
    claimed = await session.scalar(
        update(Ticket)
        .where(
            Ticket.id == ticket_id,
            Ticket.scanned_at.is_(None),
            Ticket.booking_id.in_(
                select(Booking.id).where(Booking.status == BookingStatus.CONFIRMED)
            ),
        )
        .values(scanned_at=func.now(), scanned_by=admin.user_id)
        .returning(Ticket.id)
    )
    row = (
        await session.execute(
            select(Ticket.scanned_at, Venue.name, VenueTable.label)
            .join(Booking, Booking.id == Ticket.booking_id)
            .join(VenueTable, VenueTable.id == Booking.table_id)
            .join(Venue, Venue.id == VenueTable.venue_id)
            .where(Ticket.id == ticket_id)
        )
    ).one_or_none()

    if row is None:
        result: ScanResult = "invalid"
    else:
        result = "valid" if claimed else "already_used"
    audit.record(
        session,
        f"ticket.scan_{result}",
        actor_id=admin.user_id,
        entity_type="ticket",
        entity_id=ticket_id,
    )
    await session.commit()
    if row is None:
        return ScanOutcome("invalid")
    return ScanOutcome(result, venue_name=row[1], table_label=row[2], scanned_at=row[0])
