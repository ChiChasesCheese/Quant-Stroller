"""Shared average-price / flip math for the paper brokers (qs-6yyk.16).

Before this module, the same weighted-average-cost upsert was written out three
times: ``PaperBroker._upsert_position`` (``broker/paper.py``),
``PaperOptionsBroker._upsert`` (``broker/paper_options.py``, qs-9f45's own words:
"verbatim copy" / a verbatim copy of the first), and the resident position keeper's
``PositionState.apply`` (``execution/positions.py``, retired in this same ticket —
its only production consumers were its own tests and the two probes below, which
now call :func:`apply_fill` directly). All three implement the identical rule,
discovered the hard way by ``qs-7hjy`` / ``qs-9f45``: sign alone cannot tell a
*reduction* from a *reversal*.

    | fill relative to the existing leg | resulting average price          |
    |------------------------------------|----------------------------------|
    | same direction (or opening flat)   | weighted average                 |
    | opposite direction, smaller        | unchanged (surviving leg's cost) |
    | opposite direction, larger (flip)  | the fill price (new leg, new cost)|

The discriminant is **magnitude**, ``abs(fill_qty) > abs(qty)``, not
``qty * fill_qty < 0`` — the latter is also true for a partial close, which must
NOT reprice. A partial close (`abs(fill_qty) < abs(qty)`) keeps the survivor's
cost basis; a fill that exactly zeroes the position is flat, not a flip.
"""

from __future__ import annotations

#: Below this, a signed qty is treated as flat. Matches every copy this module
#: replaces (``PaperBroker``/``PaperOptionsBroker``'s ``1e-12`` literal and
#: ``PositionState``'s ``_QTY_EPS``).
_QTY_EPS = 1e-12


def apply_fill(
    qty: float, avg_price: float, fill_qty: float, fill_price: float
) -> tuple[float, float]:
    """Fold one fill into a position's (signed qty, average price).

    ``fill_qty`` is signed the same way the three copies passed their
    ``qty_delta``/``signed`` argument: positive grows the long leg (or shrinks a
    short one), negative the opposite. ``qty``/``avg_price`` is the position
    BEFORE this fill (``0.0``/``0.0`` for flat — opening a flat position is just
    the "same direction" branch with nothing to average against).

    Returns the position AFTER the fill. A result that nets to (within
    :data:`_QTY_EPS` of) zero comes back as exactly ``(0.0, 0.0)`` — callers that
    represent "no position" by absence (both paper brokers pop the dict entry)
    treat that as their signal to drop the entry rather than store a flat one.
    """
    new_qty = qty + fill_qty
    if abs(new_qty) < _QTY_EPS:
        return 0.0, 0.0
    if qty == 0.0:
        # Opening from flat: the new leg's cost IS the fill, same formula as the
        # weighted-average branch below would give (0*0 + fill_price*fill_qty) /
        # fill_qty, just without dividing by zero if qty happened to be 0.0 already.
        return new_qty, fill_price
    if qty * fill_qty < 0:
        reverses = abs(fill_qty) > abs(qty)
        new_avg = fill_price if reverses else avg_price
    else:
        new_avg = (avg_price * qty + fill_price * fill_qty) / new_qty
    return new_qty, new_avg
