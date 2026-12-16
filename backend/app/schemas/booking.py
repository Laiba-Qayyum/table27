import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.models import BookingStatus


class HoldRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    table_id: uuid.UUID


class BookingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    table_id: uuid.UUID
    status: BookingStatus
    amount_cents: int
    hold_expires_at: datetime
    created_at: datetime


class QueueStatusOut(BaseModel):
    admitted: bool
    position: int
    degraded: bool


class TableState(BaseModel):
    table_id: uuid.UUID
    state: Literal["available", "held", "booked"]


class BookingSummary(BookingOut):
    venue_name: str
    venue_slug: str
    table_label: str
