"""The execution gate's whole-book engine does not charge the A-shares 5-CNY-per-order minimum
commission (qs-qhxw, the first step of podS / qs-2ytu.9).

`config/markets/cn_stock.yaml` says ``fees.min_fee: 5`` (a 5 CNY minimum commission per order),
and `quant.core.cost_model.cost_profile("cn.stock")` also lays it over every scenario
(``CostScenario.min_fee`` / ``effective_fee_bps(notional)``). But **neither engine charges it**:

* VectorEngine (the research gate) takes only a proportional bps -- it does not know the capital
  and therefore not the per-name notional, so the caller can only manually
  ``resolve_fee_bps(..., notional=<per-name budget>)`` to spread the floor into a constant;
  ``run_experiment(market="cn.stock", cost_scenario=...)`` by default **does not pass notional**,
  so for any wide book whose floor was not spread by hand, the research gate charges a purely
  proportional fee. This is the structural limit of "not knowing the capital", not the claim of
  this probe.
* `quant.backtest.book_engine.BookNautilusEngine` (the execution-gate side of ``book_e2e``)
  **does** know the capital, the amount of every real fill, and ``market="cn.stock"`` -- yet
  ``reconstruct_book_equity`` and ``on_order_filled`` deduct fees only as the proportional
  ``commission_bps``. A 1,000 CNY fill at 2.5 bps is charged only 0.25 CNY, while the broker
  really collects 5 CNY. podI2 (qs-2ytu.1) measured 99.6% of fills below the floor (median 686
  CNY), and this residual is about 88 bps/year of NAV -- the execution gate was supposed to see
  it, and the result was that the pod script made it up after the fact, fill by fill.

**Claim**: ``BookNautilusEngine.run(..., market="cn.stock")`` charges at least
``market_min_fee("cn.stock")`` CNY on every fill.

(Originally xfail strict; fixed by the PR of podAA / qs-2ytu.10 -- ``BookNautilusEngine`` now
charges ``max(min_fee, rate x notional)`` per order via ``fill_commission``, and
``on_order_filled`` and ``reconstruct_book_equity`` share the same rule -- and now turned into a
permanent regression guard.)

**Positive control**: the same measurement (flat prices, a single opening fill, look at how much
cash/NAV drops) must read >= 5 CNY when the proportional fee is high enough (100 bps -> a 10 CNY
charge on a 1,000 CNY fill >= 5 CNY) -- proving this measurement really can read commission, and
the red light is not a measurement that cannot read anything.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.backtest.book_engine import BookNautilusEngine
from quant.core.cost_model import market_min_fee

_CODE = "600000.XSHG"
# one lot of 100 shares = 1,000 CNY -- far below the 20,000 CNY break-even of the 5 CNY floor at
# 2.5 bps
_PX = 10.0


def _flat_bars(n: int = 10) -> dict[str, pd.DataFrame]:
    idx = pd.date_range("2024-01-02", periods=n, freq="B", tz="UTC")
    px = np.full(n, _PX)
    return {
        _CODE: pd.DataFrame(
            {
                "ts": idx,
                "open": px,
                "high": px + 1e-3,
                "low": px - 1e-3,
                "close": px,
                "volume": 1e7,
            }
        )
    }


def _commission_paid(commission_bps: float | None) -> tuple[float, float]:
    """(notional of the opening fill, the money NAV lost because of it). Prices are flat
    throughout, so the only thing that can reduce NAV is commission."""
    bars = _flat_bars()
    idx = pd.DatetimeIndex(bars[_CODE]["ts"]).tz_localize(None)
    starting = 100_000.0
    # a 1% position = 1,000 CNY = exactly one lot
    w = pd.DataFrame({_CODE: [0.01] * len(idx)}, index=idx)
    res = BookNautilusEngine(starting_balance=starting, commission_bps=commission_bps).run(
        w, bars, market="cn.stock"
    )
    assert len(res.fills) == 1, "probe precondition: exactly one opening fill"
    notional = float((res.fills["qty"].abs() * res.fills["px"]).sum())
    return notional, starting - float(res.equity.iloc[-1])


def test_book_engine_charges_cn_min_fee_per_fill() -> None:
    notional, paid = _commission_paid(None)  # None -> market yaml fee (2.5 bps)
    assert notional == pytest.approx(1_000.0, rel=0.01)
    assert paid >= market_min_fee("cn.stock") - 1e-6


def test_commission_measurement_reads_a_fee_positive_control() -> None:
    notional, paid = _commission_paid(100.0)  # 100 bps on 1,000 CNY = 10 CNY >= 5 CNY
    assert notional == pytest.approx(1_000.0, rel=0.01)
    assert paid == pytest.approx(notional * 100.0 / 1e4, rel=0.01)
    assert paid >= market_min_fee("cn.stock")
    assert market_min_fee("cn.stock") == 5.0  # the floor the claim is about really is in the yaml
