"""Order lifecycle state machine + in-flight confirmation barrier (qs-8ps).

In-flight = SUBMITTED (sent, venue ack not yet applied). Cancel/modify must raise
InFlightBarrierError from the state machine — never fall through to a venue error.
"""

from __future__ import annotations

import pytest

from quant.broker.order_state import (
    TERMINAL,
    IllegalOrderTransitionError,
    InFlightBarrierError,
    ensure_mutable,
    is_in_flight,
    transition,
)
from quant.core.types import OrderStatus


def test_submitted_is_in_flight() -> None:
    assert is_in_flight(OrderStatus.SUBMITTED)
    assert not is_in_flight(OrderStatus.OPEN)
    assert not is_in_flight(OrderStatus.PENDING)
    assert not is_in_flight(OrderStatus.PARTIAL)


def test_ensure_mutable_blocks_in_flight_cancel_and_modify() -> None:
    with pytest.raises(InFlightBarrierError, match="cancel"):
        ensure_mutable(OrderStatus.SUBMITTED, action="cancel")
    with pytest.raises(InFlightBarrierError, match="modify"):
        ensure_mutable(OrderStatus.SUBMITTED, action="modify")


def test_ensure_mutable_allows_acked_and_local() -> None:
    ensure_mutable(OrderStatus.OPEN, action="cancel")
    ensure_mutable(OrderStatus.PARTIAL, action="modify")
    ensure_mutable(OrderStatus.PENDING, action="cancel")


@pytest.mark.parametrize(
    ("src", "dst"),
    [
        (OrderStatus.PENDING, OrderStatus.SUBMITTED),
        (OrderStatus.SUBMITTED, OrderStatus.OPEN),
        (OrderStatus.SUBMITTED, OrderStatus.FILLED),
        (OrderStatus.SUBMITTED, OrderStatus.REJECTED),
        (OrderStatus.OPEN, OrderStatus.CANCELED),
        (OrderStatus.OPEN, OrderStatus.PARTIAL),
        (OrderStatus.PARTIAL, OrderStatus.FILLED),
        (OrderStatus.SUBMITTED, OrderStatus.EXPIRED),
        (OrderStatus.OPEN, OrderStatus.EXPIRED),
        (OrderStatus.PARTIAL, OrderStatus.EXPIRED),
    ],
)
def test_legal_transitions(src: OrderStatus, dst: OrderStatus) -> None:
    assert transition(src, dst) is dst


def test_cannot_cancel_while_in_flight_via_transition() -> None:
    with pytest.raises(IllegalOrderTransitionError):
        transition(OrderStatus.SUBMITTED, OrderStatus.CANCELED)


def test_expired_is_terminal_and_distinct_from_canceled() -> None:
    """EXPIRED (venue/clock timeout) and CANCELED (we asked for it) are both terminal,
    but must not collapse into each other -- that is the whole point of qs-2c17."""
    assert OrderStatus.EXPIRED in TERMINAL
    assert OrderStatus.EXPIRED != OrderStatus.CANCELED
    with pytest.raises(IllegalOrderTransitionError):
        transition(OrderStatus.EXPIRED, OrderStatus.CANCELED)
    with pytest.raises(IllegalOrderTransitionError):
        transition(
            OrderStatus.PENDING, OrderStatus.EXPIRED
        )  # not in df69's SUBMITTED/OPEN/PARTIAL list
