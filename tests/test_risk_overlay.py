from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.portfolio.risk_overlay import apply_drawdown_guard, drawdown_guard


def _ret(vals: list[float]) -> pd.Series:
    idx = pd.date_range("2020-01-01", periods=len(vals), freq="B", tz="UTC")
    return pd.Series(vals, index=idx, dtype=float)


def test_guard_starts_invested_and_de_risks_after_breach() -> None:
    r = _ret([-0.03] * 15)  # steady losses; cumulative drawdown passes 20% partway through
    scale = drawdown_guard(r, threshold=0.20)
    assert scale.iloc[0] == 1.0  # invested at the start
    assert scale.iloc[-1] == 0.0  # stood aside once drawdown breached the threshold


def test_guard_is_causal() -> None:
    # the scale at t must depend only on returns observed before t
    r = _ret([-0.03] * 15)
    full = drawdown_guard(r, threshold=0.20)
    trunc = drawdown_guard(r.iloc[:8], threshold=0.20)
    pd.testing.assert_series_equal(full.iloc[:8], trunc)


def test_guard_inert_when_never_breached() -> None:
    r = _ret([0.001] * 50)  # only gains -> never underwater
    assert (drawdown_guard(r, threshold=0.20) == 1.0).all()


def test_guarded_series_has_shallower_drawdown() -> None:
    rng = np.random.default_rng(0)
    # a series with a deep drawdown: long negative drift then recovery
    vals = list(np.r_[rng.normal(-0.01, 0.01, 80), rng.normal(0.01, 0.01, 120)])
    r = _ret(vals)
    guarded = apply_drawdown_guard(r, threshold=0.15)
    raw_dd = compute_metrics((1 + r).cumprod()).max_drawdown
    guarded_dd = compute_metrics((1 + guarded).cumprod()).max_drawdown
    assert guarded_dd > raw_dd  # shallower (closer to 0) than the unguarded series
