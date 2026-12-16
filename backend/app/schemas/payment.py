import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models import PaymentStatus


class PaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    booking_id: uuid.UUID
    status: PaymentStatus
    amount_cents: int
    currency: str
    checkout_url: str | None
    created_at: datetime


class TicketOut(BaseModel):
    id: uuid.UUID
    booking_id: uuid.UUID
    venue_name: str
    table_label: str
    qr_payload: str
    scanned_at: datetime | None


class ScanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payload: str = Field(min_length=1, max_length=256)


class ScanOut(BaseModel):
    result: str
    venue_name: str | None
    table_label: str | None
    scanned_at: datetime | None
