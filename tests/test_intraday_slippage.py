"""Intraday per-bar slippage/cost panel — reuses costs.py with a configurable floor."""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.slippage import intraday_cost_bps


def _bundle(n: int = 60, seed: int = 0) -> dict[str, pd.DataFrame]:
    idx = pd.date_range("2024-06-25 13:30", periods=n, freq="1min", tz="UTC")
    rng = np.random.default_rng(seed)
    close = pd.DataFrame(
        {a: 100 + np.cumsum(rng.normal(0, 0.05, n)) for a in ("AAA", "BBB")}, index=idx
    )
    high = close * (1 + rng.uniform(0, 0.002, (n, 2)))
    low = close * (1 - rng.uniform(0, 0.002, (n, 2)))
    volume = pd.DataFrame(rng.uniform(1e4, 1e5, (n, 2)), index=idx, columns=close.columns)
    return {"close": close, "high": high, "low": low, "volume": volume}


def test_cost_panel_shape_and_floor() -> None:
    b = _bundle()
    cost = intraday_cost_bps(b, slippage_floor_bps=2.0)
    assert cost.shape == b["close"].shape
    assert list(cost.columns) == list(b["close"].columns)
    valid = cost.to_numpy()
    valid = valid[~np.isnan(valid)]
    assert (valid >= 2.0 - 1e-9).all()  # floor respected
    assert np.isfinite(valid).all()


def test_floor_raises_minimum() -> None:
    b = _bundle()
    low_floor = intraday_cost_bps(b, slippage_floor_bps=1.0)
    high_floor = intraday_cost_bps(b, slippage_floor_bps=50.0)
    # a high floor lifts every cell to at least the floor
    assert (high_floor.to_numpy()[~np.isnan(high_floor.to_numpy())] >= 50.0 - 1e-9).all()
    assert high_floor.mean().mean() > low_floor.mean().mean()


def test_wider_spread_costs_more() -> None:
    # widen one asset's high/low range -> Corwin-Schultz spread (and cost) rises
    b = _bundle()
    b["high"]["BBB"] = b["close"]["BBB"] * 1.05
    b["low"]["BBB"] = b["close"]["BBB"] * 0.95
    cost = intraday_cost_bps(b, slippage_floor_bps=1.0)
    assert cost["BBB"].mean() > cost["AAA"].mean()
