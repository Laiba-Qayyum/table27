"""bookings with one-active-booking-per-table constraint

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATUSES = ("held", "confirmed", "expired", "cancelled", "refund_pending", "refunded")


def upgrade() -> None:
    status = postgresql.ENUM(*STATUSES, name="booking_status", create_type=False)
    status.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "bookings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column(
            "table_id",
            sa.Uuid(),
            sa.ForeignKey("venue_tables.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("status", status, nullable=False),
        sa.Column("amount_cents", sa.Integer(), nullable=False),
        sa.Column("hold_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("amount_cents > 0", name="amount_positive"),
    )
    # The double-booking guarantee: at most one held/confirmed booking per table.
    op.create_index(
        "uq_bookings_one_active_per_table",
        "bookings",
        ["table_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('held', 'confirmed')"),
    )
    # "My bookings" and the per-user hold limit count.
    op.create_index("ix_bookings_user_status", "bookings", ["user_id", "status"])
    # Expiry sweeper: only scans live holds, stays tiny as history grows.
    op.create_index(
        "ix_bookings_held_expiry",
        "bookings",
        ["hold_expires_at"],
        postgresql_where=sa.text("status = 'held'"),
    )


def downgrade() -> None:
    op.drop_table("bookings")
    sa.Enum(name="booking_status").drop(op.get_bind(), checkfirst=True)
