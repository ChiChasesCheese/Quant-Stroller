"""``quant.broker._position_math.apply_fill`` — the one shared avg-price/flip helper.

Extracted (qs-6yyk.16) from three copies: ``PaperBroker._upsert_position``,
``PaperOptionsBroker._upsert``, and the (now-retired) resident keeper's
``PositionState.apply``. The expected values below were **generated from the
original ``PositionState.apply``** (the resident keeper this ticket deletes) —
see the git history of this file / the PR description for the generator script —
then hardcoded, so this test keeps pinning the original semantics even after
``execution/positions.py`` is gone and there is nothing left to regenerate them
from. Property-style coverage: increase / reduce / flip / zero-out, both long
and short legs.
"""

from __future__ import annotations

import pytest

from quant.broker._position_math import apply_fill


@pytest.mark.parametrize(
    "name,qty,avg_price,fill_qty,fill_price,expected_qty,expected_avg",
    [
        # -- opening from flat: the new leg's cost IS the fill --
        ("open_long", 0.0, 0.0, 100.0, 10.1, 100.0, 10.1),
        ("open_short", 0.0, 0.0, -100.0, 9.9, -100.0, 9.9),
        # -- increasing an existing leg: weighted average --
        ("increase_long", 100.0, 10.1, 100.0, 20.2, 200.0, 15.15),
        ("increase_short", -100.0, 9.9, -50.0, 5.0, -150.0, 8.266666666666667),
        # -- partial close: surviving leg's cost basis is untouched --
        ("reduce_long", 100.0, 10.1, -30.0, 19.8, 70.0, 10.1),
        ("reduce_short", -100.0, 9.9, 40.0, 5.0, -60.0, 9.9),
        # -- flip through zero: old leg fully closed, new leg reprices at the fill --
        ("flip_long_to_short", 100.0, 10.1, -150.0, 19.8, -50.0, 19.8),
        ("flip_short_to_long", -100.0, 9.9, 250.0, 5.05, 150.0, 5.05),
        # -- exact zero-out: flat, not a flip --
        ("zero_out_long", 100.0, 10.1, -100.0, 15.0, 0.0, 0.0),
        ("zero_out_short", -100.0, 9.9, 100.0, 12.0, 0.0, 0.0),
    ],
)
def test_apply_fill_matches_the_retired_resident_keeper(
    name: str,
    qty: float,
    avg_price: float,
    fill_qty: float,
    fill_price: float,
    expected_qty: float,
    expected_avg: float,
) -> None:
    new_qty, new_avg = apply_fill(qty, avg_price, fill_qty, fill_price)
    assert new_qty == pytest.approx(expected_qty), name
    assert new_avg == pytest.approx(expected_avg), name


def test_reduce_is_discriminated_by_magnitude_not_sign() -> None:
    """qs-7hjy/qs-9f45's actual defect: ``qty * fill_qty < 0`` is true for BOTH a
    partial close and a flip — magnitude (``abs(fill_qty) > abs(qty)``) is the only
    thing that tells them apart, and the two must NOT share an average price."""
    reduced_qty, reduced_avg = apply_fill(100.0, 10.1, -30.0, 19.8)
    flipped_qty, flipped_avg = apply_fill(100.0, 10.1, -150.0, 19.8)

    assert reduced_qty == pytest.approx(70.0)
    assert reduced_avg == pytest.approx(10.1), "reduction keeps the survivor's cost basis"

    assert flipped_qty == pytest.approx(-50.0)
    assert flipped_avg == pytest.approx(19.8), "flip reprices the new leg at the fill"


def test_zero_out_returns_the_flat_sentinel() -> None:
    """A fill that exactly nets to zero returns ``(0.0, 0.0)`` — callers that
    represent "no position" by dict-entry absence use this as their pop signal."""
    assert apply_fill(100.0, 10.1, -100.0, 15.0) == (0.0, 0.0)
    assert apply_fill(-100.0, 9.9, 100.0, 12.0) == (0.0, 0.0)
