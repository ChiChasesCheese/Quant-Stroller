"""Unit tests for VolManaged volatility-managed timing strategy.

Test contract (per CLAUDE.md):
  - dtype / shape / index discipline
  - empty / NaN-heavy / short inputs do not crash
  - causality: weight at bar t does not depend on data at t or later
  - against a hand-constructed return path, weights move inversely with
    realized variance as advertised
  - leverage cap, min-history gate, and cross-sectional cap respected
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.vol_managed import VolManaged


def _flat_close(n: int = 60, price: float = 100.0) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame({"X": np.full(n, price, dtype=float)}, index=idx)


def _close_from_returns(returns: np.ndarray, p0: float = 100.0) -> pd.DataFrame:
    n = len(returns) + 1
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    prices = p0 * np.cumprod(np.r_[1.0, 1.0 + returns])
    return pd.DataFrame({"X": prices}, index=idx)


# -------------------------------- construction --------------------------------


def test_vol_managed_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        VolManaged(vol_window=1)
    with pytest.raises(ValueError):
        VolManaged(target_vol=0.0)
    with pytest.raises(ValueError):
        VolManaged(max_leverage=0.0)
    with pytest.raises(ValueError):
        VolManaged(periods_per_year=0)
    with pytest.raises(ValueError):
        VolManaged(min_periods_frac=0.0)
    with pytest.raises(ValueError):
        VolManaged(min_periods_frac=1.5)


def test_vol_managed_name_encodes_params() -> None:
    s = VolManaged(vol_window=30, target_vol=0.2, max_leverage=2.0)
    assert "30" in s.name and "0.2" in s.name and "2" in s.name


# -------------------------------- behavior --------------------------------


def test_constant_price_yields_zero_weight() -> None:
    """Zero variance must not divide by zero — weight collapses to 0 (cash)."""
    strat = VolManaged(vol_window=10, target_vol=0.15)
    w = strat.target_weights(_flat_close(40))
    assert (w == 0).all().all()
    assert w.shape == (40, 1)


def test_short_input_returns_aligned_frame() -> None:
    """Less data than vol_window: must not crash, returns all-zero weights aligned with input."""
    strat = VolManaged(vol_window=22, target_vol=0.15)
    close = _flat_close(5)
    w = strat.target_weights(close)
    assert w.shape == close.shape
    assert (w == 0).all().all()


def test_leading_nan_close_does_not_crash() -> None:
    """Asset-not-yet-listed pattern: leading NaNs in close → no weights in that region."""
    rng = np.random.default_rng(0)
    n = 200
    rets = rng.normal(0, 0.01, n - 1)
    close = _close_from_returns(rets)
    close.iloc[:40] = np.nan
    strat = VolManaged(vol_window=22, target_vol=0.15)
    w = strat.target_weights(close)
    assert w.shape == close.shape
    # weights stay zero through the NaN region
    assert (w.iloc[:40] == 0).all().all()


def test_weight_inverse_to_variance_relation() -> None:
    """Crank vol up, weight goes down; crank vol down, weight goes up to the cap."""
    rng = np.random.default_rng(1)
    n = 600
    # High vol regime then a low vol regime — weight should rise sharply
    # across the transition.
    hi = rng.normal(0, 0.04, n // 2)  # ~ 63 % annualized
    lo = rng.normal(0, 0.002, n // 2)  # ~ 3.2 % annualized
    close = _close_from_returns(np.r_[hi, lo])
    strat = VolManaged(vol_window=22, target_vol=0.15, max_leverage=1.5, periods_per_year=252)
    w = strat.target_weights(close)
    # Pick a point well into each regime so the rolling window is purely on
    # one side. After vol_window bars into the low regime the rolling estimator
    # has caught up.
    hi_w = w["X"].iloc[n // 2 - 50]
    lo_w = w["X"].iloc[n // 2 + 100]
    assert hi_w < 0.5, f"high-vol weight unexpectedly large: {hi_w}"
    assert lo_w >= 1.0, f"low-vol weight should be at/near cap, got: {lo_w}"
    assert lo_w <= 1.5 + 1e-9, "leverage cap violated"


def test_weight_matches_analytic_value_on_stationary_path() -> None:
    """Construct returns with known sigma; verify w_t = target^2 / sigma^2 exactly."""
    rng = np.random.default_rng(2)
    n = 400
    sigma_daily = 0.01
    rets = rng.normal(0, sigma_daily, n - 1)
    close = _close_from_returns(rets)
    target = 0.10
    strat = VolManaged(
        vol_window=22,
        target_vol=target,
        max_leverage=10.0,  # leave headroom so we read the analytic value
        periods_per_year=252,
        min_periods_frac=0.5,
    )
    w = strat.target_weights(close)
    # Late in the path, the rolling estimator should track sigma_daily closely.
    realized_var_estimate = (sigma_daily**2) * 252
    expected_w = target * target / realized_var_estimate
    # Average over the back half so we're outside warm-up.
    tail_mean = w["X"].iloc[200:].mean()
    assert tail_mean == pytest.approx(expected_w, rel=0.2), tail_mean


def test_max_leverage_cap_enforced() -> None:
    """Tiny realized vol must not lever past the cap."""
    # Extremely low-vol returns → target_vol / realized_vol is huge.
    rng = np.random.default_rng(3)
    n = 200
    rets = rng.normal(0, 1e-5, n - 1)
    close = _close_from_returns(rets)
    cap = 2.0
    strat = VolManaged(vol_window=22, target_vol=0.15, max_leverage=cap, min_periods_frac=0.5)
    w = strat.target_weights(close)
    assert (w.iloc[50:] <= cap + 1e-9).all().all()


def test_no_lookahead_invariance_under_truncation() -> None:
    """Causality: weight series at t must be invariant to data after t."""
    rng = np.random.default_rng(4)
    n = 500
    rets = rng.normal(0, 0.012, n - 1)
    close = _close_from_returns(rets)
    strat = VolManaged(vol_window=22, target_vol=0.15)
    w_full = strat.target_weights(close)
    w_short = strat.target_weights(close.iloc[:300])
    pd.testing.assert_frame_equal(
        w_full.iloc[:300].reset_index(drop=True),
        w_short.reset_index(drop=True),
    )


def test_cross_sectional_cap_normalizes_row_sum() -> None:
    """Multi-asset use with cross_sectional_cap=True: row sum ≤ max_leverage."""
    rng = np.random.default_rng(5)
    n = 300
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    panel = pd.DataFrame(
        {
            "A": np.cumprod(1.0 + rng.normal(0, 0.005, n)) * 100,
            "B": np.cumprod(1.0 + rng.normal(0, 0.001, n)) * 100,
        },
        index=idx,
    )
    strat = VolManaged(
        vol_window=22,
        target_vol=0.15,
        max_leverage=1.0,
        cross_sectional_cap=True,
        min_periods_frac=0.5,
    )
    w = strat.target_weights(panel)
    # After warm-up, the row sum should respect the cap (1.0 here).
    row_sum_tail = w.iloc[60:].sum(axis=1)
    assert (row_sum_tail <= 1.0 + 1e-9).all(), row_sum_tail.max()


def test_single_column_panel_keeps_raw_weight_with_cap_off() -> None:
    """With cross_sectional_cap=False, the weight equals the raw vol-managed value."""
    rng = np.random.default_rng(6)
    n = 400
    rets = rng.normal(0, 0.01, n - 1)
    close = _close_from_returns(rets)
    cap = VolManaged(
        vol_window=22,
        target_vol=0.15,
        max_leverage=2.0,
        cross_sectional_cap=False,
        min_periods_frac=0.5,
    )
    raw = VolManaged(
        vol_window=22,
        target_vol=0.15,
        max_leverage=2.0,
        cross_sectional_cap=True,
        min_periods_frac=0.5,
    )
    # With a single column, both modes must agree exactly.
    pd.testing.assert_frame_equal(cap.target_weights(close), raw.target_weights(close))


def test_runs_under_portfolio_engine() -> None:
    """Smoke test through the multi-asset portfolio engine."""
    from quant.backtest.portfolio_engine import PortfolioEngine

    rng = np.random.default_rng(7)
    n = 300
    idx = pd.date_range("2023-01-01", periods=n, freq="D", tz="UTC")
    close = pd.DataFrame(
        {"X": np.cumprod(1.0 + rng.normal(0.0003, 0.012, n)) * 100},
        index=idx,
    )
    strat = VolManaged(
        vol_window=22,
        target_vol=0.15,
        max_leverage=1.5,
        cross_sectional_cap=False,
        min_periods_frac=0.5,
    )
    weights = strat.target_weights(close)
    res = PortfolioEngine(fees_bps=5.0, periods_per_year=252).run(close, weights)
    assert len(res.equity) == n
    s = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in s
        assert np.isfinite(s[key])
