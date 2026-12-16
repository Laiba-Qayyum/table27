import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class VenueOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    slug: str
    name: str
    area: str
    description: str
    event_starts_at: datetime


class TableOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    label: str
    capacity: int
    price_cents: int
    zone: str
    x: int
    y: int
