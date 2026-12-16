import itertools

import pytest

from app.models import Booking, BookingStatus
from app.services.booking_state import TRANSITIONS, InvalidTransition, can_transition, transition

S = BookingStatus

ALLOWED = {
    (S.HELD, S.CONFIRMED),
    (S.HELD, S.EXPIRED),
    (S.HELD, S.CANCELLED),
    (S.EXPIRED, S.CONFIRMED),
    (S.EXPIRED, S.REFUND_PENDING),
    (S.CANCELLED, S.REFUND_PENDING),
    (S.REFUND_PENDING, S.REFUNDED),
}


def test_every_status_has_a_transition_entry() -> None:
    assert set(TRANSITIONS) == set(BookingStatus)


@pytest.mark.parametrize(("current", "target"), list(itertools.product(S, S)))
def test_transition_table_is_exactly_as_designed(current: S, target: S) -> None:
    assert can_transition(current, target) == ((current, target) in ALLOWED)


def test_terminal_states() -> None:
    assert TRANSITIONS[S.CONFIRMED] == frozenset()
    assert TRANSITIONS[S.REFUNDED] == frozenset()


def test_transition_mutates_or_raises() -> None:
    booking = Booking(status=S.HELD)
    transition(booking, S.CONFIRMED)
    assert booking.status == S.CONFIRMED
    with pytest.raises(InvalidTransition):
        transition(booking, S.CANCELLED)  # a paid booking cannot be "cancelled" as a hold
    assert booking.status == S.CONFIRMED
