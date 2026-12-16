"""The booking state machine. Every status change goes through `transition`.

held ──pay──▶ confirmed
 │ ╲
 │  ╲cancel──▶ cancelled ──late pay──▶ refund_pending ──▶ refunded
 │                                        ▲
 └─timeout─▶ expired ──late pay, table free──▶ confirmed
                └────late pay, table gone────┘
"""

from app.core.errors import Conflict
from app.models.booking import Booking, BookingStatus

S = BookingStatus

TRANSITIONS: dict[BookingStatus, frozenset[BookingStatus]] = {
    S.HELD: frozenset({S.CONFIRMED, S.EXPIRED, S.CANCELLED}),
    S.EXPIRED: frozenset({S.CONFIRMED, S.REFUND_PENDING}),
    S.CANCELLED: frozenset({S.REFUND_PENDING}),
    S.REFUND_PENDING: frozenset({S.REFUNDED}),
    S.CONFIRMED: frozenset(),
    S.REFUNDED: frozenset(),
}


class InvalidTransition(Conflict):
    code = "invalid_transition"


def can_transition(current: BookingStatus, target: BookingStatus) -> bool:
    return target in TRANSITIONS[current]


def transition(booking: Booking, target: BookingStatus) -> None:
    if not can_transition(booking.status, target):
        raise InvalidTransition(f"Booking cannot go from {booking.status} to {target}")
    booking.status = target
