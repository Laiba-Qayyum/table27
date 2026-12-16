from typing import Any

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.api.deps import AdminUser, SessionDep
from app.core.metrics import TICKET_SCANS
from app.models import AuditLog, Booking, BookingStatus, Payment, PaymentStatus, Ticket
from app.schemas.payment import ScanOut, ScanRequest
from app.services import tickets as ticket_service

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.post("/scan")
async def scan_ticket(body: ScanRequest, admin: AdminUser, session: SessionDep) -> ScanOut:
    outcome = await ticket_service.scan(session, admin, body.payload)
    TICKET_SCANS.labels(outcome.result).inc()
    return ScanOut(
        result=outcome.result,
        venue_name=outcome.venue_name,
        table_label=outcome.table_label,
        scanned_at=outcome.scanned_at,
    )


@router.get("/stats")
async def stats(_: AdminUser, session: SessionDep) -> dict[str, Any]:
    rows = await session.execute(select(Booking.status, func.count()).group_by(Booking.status))
    bookings: dict[BookingStatus, int] = {status: count for status, count in rows.all()}
    revenue = await session.scalar(
        select(func.coalesce(func.sum(Payment.amount_cents), 0)).where(
            Payment.status == PaymentStatus.SUCCEEDED
        )
    )
    refunds_pending = await session.scalar(
        select(func.count())
        .select_from(Payment)
        .where(Payment.status == PaymentStatus.REFUND_PENDING)
    )
    scanned = await session.scalar(
        select(func.count()).select_from(Ticket).where(Ticket.scanned_at.is_not(None))
    )
    return {
        "bookings": {s.value: bookings.get(s, 0) for s in BookingStatus},
        "revenue_cents": revenue,
        "refunds_pending": refunds_pending,
        "tickets_scanned": scanned,
    }


@router.get("/audit")
async def audit_log(
    _: AdminUser, session: SessionDep, limit: int = Query(default=50, ge=1, le=200)
) -> list[dict[str, Any]]:
    rows = (await session.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(limit))).all()
    return [
        {
            "id": r.id,
            "action": r.action,
            "actor_id": r.actor_id,
            "entity_type": r.entity_type,
            "entity_id": r.entity_id,
            "ip": r.ip,
            "request_id": r.request_id,
            "details": r.details,
            "created_at": r.created_at,
        }
        for r in rows
    ]
