"""Unit tests for TSMomentum.

Contract tested:
  - Constructor argument validation.
  - Output shape and dtype: same (index, columns) as input close panel.
  - Long-only invariant: weights ∈ [0, 1], row sums ∈ [0, 1].
  - Sign-signal logic: trending-up asset gets nonzero weight; trending-down
    asset gets exactly zero.
  - Inverse-vol scaling: the higher-vol asset gets a strictly smaller weight
    than a lower-vol asset, given identical signs.
  - Eligibility: leading NaNs ⇒ zero weight in the NaN region.
  - Causality: truncating the *tail* of the input doesn't change the *head*
    of the weights — i.e., weights[:k] computed on close[:k] match
    weights[:k] computed on close[:k+m] for any m ≥ 0.
  - Rebalance cadence: weights only change on bars where
    (bar_index % rebalance_period) == 0.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.ts_momentum import TSMomentum


def _make_panel(
    closes: dict[str, np.ndarray],
    start: str = "2024-01-01",
) -> pd.DataFrame:
    """Build a wide (ts x asset) close panel with a UTC DatetimeIndex."""
    n = max(len(v) for v in closes.values())
    idx = pd.date_range(start, periods=n, freq="D", tz="UTC")
    return pd.DataFrame(closes, index=idx, dtype=float)


# ---------------- Constructor validation ----------------


def test_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TSMomentum(lookback=1)
    with pytest.raises(ValueError):
        TSMomentum(vol_lookback=1)
    with pytest.raises(ValueError):
        TSMomentum(vol_target=0.0)
    with pytest.raises(ValueError):
        TSMomentum(vol_target=-0.1)
    with pytest.raises(ValueError):
        TSMomentum(rebalance_period=0)
    with pytest.raises(ValueError):
        TSMomentum(periods_per_year=0)
    with pytest.raises(ValueError):
        TSMomentum(min_history=1)


# ---------------- Shape & long-only invariants ----------------


def test_output_shape_matches_input() -> None:
    rng = np.random.default_rng(0)
    n, k = 400, 4
    close = _make_panel({f"A{i}": 100 + np.cumsum(rng.normal(0, 1, n)) for i in range(k)})
    w = TSMomentum(lookback=63, vol_lookback=63, min_history=63).target_weights(close)
    assert w.shape == close.shape
    assert list(w.columns) == list(close.columns)
    assert w.index.equals(close.index)


def test_weights_are_in_unit_interval() -> None:
    rng = np.random.default_rng(1)
    n = 600
    close = _make_panel(
        {
            "A": 100 + np.cumsum(rng.normal(0.05, 1.0, n)),
            "B": 100 + np.cumsum(rng.normal(-0.05, 1.0, n)),
            "C": 100 + np.cumsum(rng.normal(0.0, 2.0, n)),
        }
    )
    w = TSMomentum(lookback=63, vol_lookback=63).target_weights(close)
    assert (w >= 0.0).all().all()
    assert (w <= 1.0 + 1e-12).all().all()
    row_sum = w.sum(axis=1)
    assert (row_sum >= -1e-12).all()
    assert (row_sum <= 1.0 + 1e-12).all()


# ---------------- Sign signal logic ----------------


def test_monotone_up_asset_gets_positive_weight() -> None:
    """A pure trending-up series: trailing return is always positive after the
    warm-up, so the asset should carry a nonzero weight on rebalance bars."""
    n = 400
    close = _make_panel({"UP": np.linspace(100.0, 200.0, n)})
    w = TSMomentum(lookback=63, vol_lookback=63, min_history=63, rebalance_period=1).target_weights(
        close
    )
    # After warm-up the weight must be strictly positive
    assert (w["UP"].iloc[200:] > 0).all()


def test_monotone_down_asset_gets_zero_weight() -> None:
    """A pure trending-down series: trailing return is always negative after
    warm-up, so the long-only TSMOM should hold zero weight."""
    n = 400
    close = _make_panel({"DOWN": np.linspace(200.0, 100.0, n)})
    w = TSMomentum(lookback=63, vol_lookback=63, min_history=63, rebalance_period=1).target_weights(
        close
    )
    assert (w["DOWN"].iloc[200:] == 0.0).all()


def test_mixed_basket_picks_only_positive_trends() -> None:
    n = 400
    close = _make_panel(
        {
            "UP": np.linspace(100.0, 200.0, n),
            "DOWN": np.linspace(200.0, 100.0, n),
        }
    )
    w = TSMomentum(lookback=63, vol_lookback=63, min_history=63, rebalance_period=1).target_weights(
        close
    )
    # After warm-up the UP asset has positive weight, DOWN zero.
    tail = w.iloc[200:]
    assert (tail["UP"] > 0).all()
    assert (tail["DOWN"] == 0.0).all()


# ---------------- Inverse-vol scaling ----------------


def test_higher_vol_asset_gets_smaller_weight() -> None:
    """Two assets, both trending up; one has 4x the daily vol. The high-vol
    asset should get a strictly smaller weight at every rebalance bar where
    both are eligible and both fire long."""
    rng = np.random.default_rng(7)
    n = 400
    # LOWVOL: drift 0.001, sd 0.005 → annualized ~8%
    lowvol = 100 * np.exp(np.cumsum(rng.normal(0.001, 0.005, n)))
    # HIGHVOL: drift 0.001, sd 0.02 → annualized ~32%
    highvol = 100 * np.exp(np.cumsum(rng.normal(0.001, 0.02, n)))
    close = _make_panel({"LOWVOL": lowvol, "HIGHVOL": highvol})
    w = TSMomentum(
        lookback=63, vol_lookback=63, vol_target=0.10, rebalance_period=1
    ).target_weights(close)
    tail = w.iloc[200:]
    both_long = (tail["LOWVOL"] > 0) & (tail["HIGHVOL"] > 0)
    # When both fire long, lowvol should always get strictly more weight.
    assert both_long.any()
    assert (tail.loc[both_long, "LOWVOL"] > tail.loc[both_long, "HIGHVOL"]).all()


# ---------------- Eligibility / NaN handling ----------------


def test_leading_nan_region_has_zero_weight() -> None:
    rng = np.random.default_rng(2)
    n = 400
    series = 100 + np.cumsum(rng.normal(0.0, 1.0, n))
    series_nan = series.copy()
    series_nan[:80] = np.nan
    close = _make_panel({"X": series_nan})
    w = TSMomentum(lookback=63, vol_lookback=63, min_history=63).target_weights(close)
    # Inside the NaN region no weight can be assigned.
    assert (w.iloc[:80] == 0.0).all().all()


def test_short_panel_yields_all_zero_weights() -> None:
    """Panel shorter than min_history: every weight should be zero."""
    close = _make_panel({"A": np.linspace(100, 110, 30)})
    w = TSMomentum(lookback=63, vol_lookback=63, min_history=63).target_weights(close)
    assert (w == 0.0).all().all()


# ---------------- Causality (lookahead reflexive test) ----------------


def test_weights_at_t_independent_of_future_data() -> None:
    """If we strip the tail of the panel, the head of the weight matrix must
    be unchanged. This is the structural look-ahead check."""
    rng = np.random.default_rng(3)
    n = 500
    full = _make_panel(
        {
            "A": 100 + np.cumsum(rng.normal(0.0, 1.0, n)),
            "B": 100 + np.cumsum(rng.normal(0.0, 1.0, n)),
        }
    )
    strat = TSMomentum(lookback=63, vol_lookback=63, rebalance_period=21)
    w_full = strat.target_weights(full)
    cutoff = 300
    w_short = strat.target_weights(full.iloc[:cutoff])
    # The first `cutoff` rows of the long-run weights must match exactly.
    pd.testing.assert_frame_equal(
        w_full.iloc[:cutoff].reset_index(drop=True),
        w_short.reset_index(drop=True),
        check_exact=False,
        atol=1e-12,
        rtol=1e-12,
    )


# ---------------- Rebalance cadence ----------------


def test_weights_only_change_on_rebalance_bars() -> None:
    """With rebalance_period=21 and arbitrary daily signal noise, weights
    should be piecewise-constant between rebalance bars."""
    rng = np.random.default_rng(4)
    n = 300
    close = _make_panel(
        {
            "A": 100 + np.cumsum(rng.normal(0.0, 1.0, n)),
            "B": 100 + np.cumsum(rng.normal(0.0, 1.0, n)),
        }
    )
    strat = TSMomentum(lookback=63, vol_lookback=63, rebalance_period=21)
    w = strat.target_weights(close)
    # Between rebalance bars, weight rows must be identical.
    for t in range(1, n):
        if t % 21 != 0:
            assert (w.iloc[t] == w.iloc[t - 1]).all(), f"weight changed off-rebalance at t={t}"


# ---------------- Engine integration ----------------


def test_runs_through_portfolio_engine() -> None:
    """Smoke test: TSMomentum can be consumed by PortfolioEngine and produces
    a finite equity curve."""
    from quant.backtest.portfolio_engine import PortfolioEngine

    rng = np.random.default_rng(5)
    n = 600
    close = _make_panel(
        {
            "A": 100 * np.exp(np.cumsum(rng.normal(0.001, 0.01, n))),
            "B": 100 * np.exp(np.cumsum(rng.normal(0.0005, 0.012, n))),
            "C": 100 * np.exp(np.cumsum(rng.normal(0.0, 0.015, n))),
        }
    )
    w = TSMomentum(lookback=63, vol_lookback=63, rebalance_period=21).target_weights(close)
    res = PortfolioEngine(init_cash=10_000.0, fees_bps=5.0, periods_per_year=252).run(close, w)
    assert len(res.equity) == len(close)
    assert np.isfinite(res.equity.iloc[-1])
    assert res.equity.iloc[-1] > 0  # cash never went negative
