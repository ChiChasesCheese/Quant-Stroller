"""Order lifecycle state machine + in-flight confirmation barrier (qs-8ps).

In-flight = SUBMITTED (sent, venue ack not yet applied). Cancel/modify must raise
InFlightBarrierError from the state machine — never fall through to a venue error.
"""

from __future__ import annotations

from itertools import product

import pytest

from quant.broker.order_state import (
    TERMINAL,
    IllegalOrderTransitionError,
    InFlightBarrierError,
    advance,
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


# ---- qs-p6sx: advance() — the clamp venue adapters report a status through ----------


@pytest.mark.parametrize(
    ("current", "reported"),
    [
        (OrderStatus.PENDING, OrderStatus.SUBMITTED),
        (OrderStatus.PENDING, OrderStatus.FILLED),
        (OrderStatus.SUBMITTED, OrderStatus.OPEN),
        (OrderStatus.OPEN, OrderStatus.FILLED),
    ],
)
def test_advance_agrees_with_transition_on_a_legal_single_hop(
    current: OrderStatus, reported: OrderStatus
) -> None:
    """Where the state machine already has an answer, advance() must not invent another."""
    assert advance(current, reported) is transition(current, reported)


@pytest.mark.parametrize(
    ("current", "reported"),
    [
        (OrderStatus.PENDING, OrderStatus.OPEN),  # sent + venue-acked in one round trip
        (OrderStatus.PENDING, OrderStatus.PARTIAL),
        (OrderStatus.PENDING, OrderStatus.EXPIRED),
        (OrderStatus.SUBMITTED, OrderStatus.CANCELED),  # venue acked, then canceled it
    ],
)
def test_advance_accepts_a_collapsed_multi_hop_report(
    current: OrderStatus, reported: OrderStatus
) -> None:
    """A venue report is not a single hop: intermediates we never observed still happened.

    The reverse assertion is the point — transition() REFUSES each of these (it only
    knows single hops), so advance() is doing real work here, not delegating."""
    with pytest.raises(IllegalOrderTransitionError):
        transition(current, reported)
    assert advance(current, reported) is reported


@pytest.mark.parametrize(
    ("current", "reported"),
    [
        (OrderStatus.FILLED, OrderStatus.OPEN),  # the delayed OPEN that must not un-fill
        (OrderStatus.FILLED, OrderStatus.CANCELED),  # first terminal wins
        (OrderStatus.CANCELED, OrderStatus.OPEN),
        (OrderStatus.OPEN, OrderStatus.PENDING),
        (OrderStatus.PARTIAL, OrderStatus.OPEN),
    ],
)
def test_advance_ignores_a_regression_instead_of_raising(
    current: OrderStatus, reported: OrderStatus
) -> None:
    """Out-of-order/duplicate venue messages are routine — dropping one must not take
    the process down mid-submit, which is why this swallows where transition() raises."""
    with pytest.raises(IllegalOrderTransitionError):
        transition(current, reported)
    assert advance(current, reported) is current


@pytest.mark.parametrize(
    "status", [OrderStatus.OPEN, OrderStatus.PARTIAL, OrderStatus.FILLED, OrderStatus.PENDING]
)
def test_advance_is_a_no_op_on_a_redelivered_status(status: OrderStatus) -> None:
    """The same message twice (venue retry) leaves the order exactly where it was."""
    assert advance(status, status) is status


def test_advance_never_lowers_the_persisted_rank_for_any_pair() -> None:
    """The claim this whole PR rests on, over the FULL 8x8 product — not a sample.

    ``advance`` is safe only because the reachability closure of ``_ALLOWED`` (here)
    happens to be monotone under ``_STATE_RANK`` (in ``quant.execution.trade_db``). That
    is an agreement between two modules that nothing enforces: add ``OPEN`` to
    ``_ALLOWED[PARTIAL]`` — a plausible edit, a venue that un-partials a resting order —
    and ``advance(PARTIAL, OPEN)`` starts silently waving through rank 3 -> 2 while every
    hand-written example above stays green. Reaching across into the other module's
    private rank table is deliberate: the cross-module agreement IS the thing under test.
    """
    from quant.execution.trade_db import _STATE_RANK

    for current, reported in product(OrderStatus, repeat=2):
        got = advance(current, reported)
        assert _STATE_RANK[got.value] >= _STATE_RANK[current.value], (
            f"advance({current.value}, {reported.value}) = {got.value} lowered the rank"
        )
        if current in TERMINAL:
            assert got is current, f"terminal {current.value} moved to {got.value}"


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
