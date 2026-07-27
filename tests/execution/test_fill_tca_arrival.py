"""An unstamped arrival price must stay unknown, not become the decision price.

``_fill_tca`` filled a missing ``arrival_price`` with ``decision_price``. That makes a fill
whose delay was never observed indistinguishable from one that genuinely had zero delay --
both report ``delay_bps == 0``. Two consumers then read the same lie differently:

* the cost-drift patrol (qs-2cm8) under-reports delay;
* drift attribution (qs-lve.13 AC3) puts the unobserved delay cost in ``residual``, the bucket
  it labels *alpha decay* -- so a data gap reads as a dead edge and an operator pulls a live
  book for the wrong reason.

``None`` is the honest value: "we were not told". The attribution already knows how to say so.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from quant.core.symbols import Symbol
from quant.core.types import Order, OrderSide, OrderStatus, OrderType
from quant.execution.engine import _fill_tca


def _order(*, decision: float, arrival: float | None, fill: float) -> Order:
    o = Order(
        client_id="c1",
        symbol=Symbol.parse("us.stock.AAA"),
        side=OrderSide.BUY,
        type=OrderType.MARKET,
        qty=10.0,
        status=OrderStatus.FILLED,
        filled_qty=10.0,
        avg_fill_price=fill,
    )
    o.decision_price = decision
    o.arrival_price = arrival
    return o


def test_an_unstamped_arrival_stays_unknown() -> None:
    tca = _fill_tca(_order(decision=100.0, arrival=None, fill=100.1), scenario="central", now=None)
    assert tca is not None
    assert tca.arrival_price is None, (
        "filling arrival with the decision price makes 'delay unmeasured' look identical to "
        "'delay was zero', and the unobserved cost then lands in the alpha-decay bucket"
    )
    assert tca.delay_bps == 0.0  # nothing observable to report...
    assert not tca.arrival_known  # ...but the report must say the difference


def test_a_stamped_arrival_equal_to_decision_is_a_real_measurement() -> None:
    """The other half: a venue that DID stamp a mid which happened to equal the decision price
    is a genuine zero, and must not be smeared with the same caveat."""
    tca = _fill_tca(
        _order(decision=100.0, arrival=100.0, fill=100.1),
        scenario="central",
        now=datetime(2025, 1, 2, tzinfo=UTC),
    )
    assert tca is not None
    assert tca.arrival_price == 100.0
    assert tca.arrival_known
    assert tca.delay_bps == 0.0


def test_trading_cost_still_measures_against_the_fill_when_arrival_is_unknown() -> None:
    """Losing the delay must not lose the slippage too: arrival->fill is unknowable without an
    arrival, so the whole decision->fill move is reported as trading rather than dropped."""
    tca = _fill_tca(_order(decision=100.0, arrival=None, fill=100.1), scenario="central", now=None)
    assert tca is not None
    assert tca.trading_bps == pytest.approx(10.0)  # the full 10bps decision->fill, not zero
