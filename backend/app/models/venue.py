import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class Venue(Base):
    __tablename__ = "venues"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    area: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text)
    event_starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class VenueTable(Base):
    __tablename__ = "venue_tables"
    __table_args__ = (
        UniqueConstraint("venue_id", "label"),
        CheckConstraint("capacity > 0", name="capacity_positive"),
        CheckConstraint("price_cents > 0", name="price_positive"),
        CheckConstraint("x BETWEEN 0 AND 100 AND y BETWEEN 0 AND 100", name="map_coords_pct"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    venue_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("venues.id", ondelete="CASCADE"))
    label: Mapped[str] = mapped_column(String(16))
    capacity: Mapped[int] = mapped_column(Integer)
    price_cents: Mapped[int] = mapped_column(Integer)  # AED fils
    zone: Mapped[str] = mapped_column(String(32))
    x: Mapped[int] = mapped_column(Integer)  # map position, percent of width
    y: Mapped[int] = mapped_column(Integer)  # map position, percent of height
