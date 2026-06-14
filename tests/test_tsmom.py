"""Unit tests for TSMomentum (time-series momentum, per-asset inverse-vol sized).

Test contract (per CLAUDE.md):
  - dtype/shape/UTC discipline at the boundary
  - empty / NaN-heavy / short inputs do not crash
  - causality: w[t] is invariant to data after t (no look-ahead)
  - against a hand-constructed two-asset panel, signals fire where the
    Moskowitz-Ooi-Pedersen sign-of-return rule predicts they must
  - gross exposure never exceeds 1.0 (long-only, no leverage)
  - holding-period gating: weights only change on rebalance bars
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.tsmom import TSMomentum


def _panel(
    close: np.ndarray, columns: list[str], freq: str = "D", start: str = "2020-01-01"
) -> pd.DataFrame:
    """close: (T, N). Returns a tz-aware (UTC) wide close DataFrame."""
    n = close.shape[0]
    idx = pd.date_range(start, periods=n, freq=freq, tz="UTC")
    return pd.DataFrame(close, index=idx, columns=columns, dtype=float)


# ---------------------------- constructor ----------------------------


def test_tsmom_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TSMomentum(lookback=1)
    with pytest.raises(ValueError):
        TSMomentum(vol_window=1)
    with pytest.raises(ValueError):
        TSMomentum(vol_target_per_asset=0)
    with pytest.raises(ValueError):
        TSMomentum(holding_period=0)
    with pytest.raises(ValueError):
        TSMomentum(periods_per_year=0)


def test_tsmom_name_encodes_params() -> None:
    s = TSMomentum(lookback=60, vol_window=30, vol_target_per_asset=0.05, holding_period=5)
    assert "60" in s.name and "30" in s.name and "0.05" in s.name and "5" in s.name


# ---------------------------- shape / dtype ----------------------------


def test_tsmom_shape_and_dtype_preserved() -> None:
    rng = np.random.default_rng(0)
    close = 100 + np.cumsum(rng.normal(0, 1, (300, 3)), axis=0)
    panel = _panel(close, ["A", "B", "C"])
    w = TSMomentum(lookback=60, vol_window=30, holding_period=5).target_weights(panel)
    assert w.shape == panel.shape
    assert w.index.equals(panel.index)
    assert list(w.columns) == ["A", "B", "C"]
    assert all(w[c].dtype.kind == "f" for c in w.columns)


def test_tsmom_gross_exposure_never_exceeds_one() -> None:
    """Cap discipline: even on absurdly-low-vol inputs (would imply huge raw
    inverse-vol weights) the row sum must stay ≤ 1.0."""
    # Two assets that BOTH trend up smoothly — both signals will fire, and
    # vol estimates will be tiny → raw weights would be huge without the cap.
    n = 400
    t = np.arange(n)
    close = np.column_stack([100 * (1 + 0.0005 * t), 50 * (1 + 0.0005 * t)])
    panel = _panel(close, ["A", "B"])
    w = TSMomentum(
        lookback=60, vol_window=30, vol_target_per_asset=0.5, holding_period=1
    ).target_weights(panel)
    row_sum = w.sum(axis=1)
    assert (row_sum <= 1.0 + 1e-9).all()
    # And at least some bars are at the cap (i.e., the cap *is* binding here).
    assert (row_sum > 0.99).any()


# ---------------------------- behavioural ----------------------------


def test_tsmom_no_signal_during_warmup() -> None:
    """Before ``min_history`` bars, no asset is eligible -> weights all zero."""
    rng = np.random.default_rng(1)
    n = 200
    close = 100 + np.cumsum(rng.normal(0, 1, (n, 2)), axis=0)
    panel = _panel(close, ["A", "B"])
    lookback, vol_window = 100, 50
    strat = TSMomentum(lookback=lookback, vol_window=vol_window, holding_period=1)
    w = strat.target_weights(panel)
    # Bars before min_history have zero weight.
    assert (w.iloc[: strat.min_history - 1] == 0).all().all()


def test_tsmom_long_when_uptrend_flat_when_downtrend() -> None:
    """An asset with positive trailing return gets a positive weight; one
    with negative trailing return gets zero. Construct a 2-asset panel where
    asset A trends up and asset B trends down over the last L bars."""
    lookback, vol_window = 60, 30
    n = 200
    t = np.arange(n)
    # Asset A: monotone up. B: monotone down for the trailing window.
    a = 100 + 0.5 * t  # up
    b = 200 - 0.5 * t  # down
    panel = _panel(np.column_stack([a, b]), ["A", "B"])
    w = TSMomentum(
        lookback=lookback,
        vol_window=vol_window,
        vol_target_per_asset=0.1,
        holding_period=1,
    ).target_weights(panel)
    # At the final bar, A's trailing-L return > 0; B's < 0.
    assert w["A"].iloc[-1] > 0
    assert w["B"].iloc[-1] == 0.0


def test_tsmom_inverse_vol_concentrates_in_low_vol_leg() -> None:
    """Two assets, both positive-trend, but B is ~3x more volatile.
    Inverse-vol sizing must give A the larger weight.

    The gross-exposure cap (if binding) scales A and B by the same factor,
    so the *relative* ordering w_A > w_B is preserved regardless. We assert
    on the ordering directly rather than trying to engineer a bar where the
    cap is non-binding."""
    rng = np.random.default_rng(2)
    n = 300
    t = np.arange(n)
    a = 100 + 0.05 * t + rng.normal(0, 0.2, n)  # gentle drift + low vol
    b = 100 + 0.05 * t + rng.normal(0, 0.6, n)  # same drift, 3x vol
    panel = _panel(np.column_stack([a, b]), ["A", "B"])
    w = TSMomentum(
        lookback=60,
        vol_window=30,
        vol_target_per_asset=0.05,
        holding_period=1,
    ).target_weights(panel)
    both_long = (w["A"] > 0) & (w["B"] > 0)
    assert both_long.any()
    # On *every* bar where both legs are on, the low-vol leg dominates.
    assert (w.loc[both_long, "A"] > w.loc[both_long, "B"]).all()


def test_tsmom_holding_period_gating() -> None:
    """Weights only change on bars where (index % holding_period == 0).
    Between rebalances the row must be bitwise identical to the last one."""
    rng = np.random.default_rng(3)
    n = 200
    close = 100 + np.cumsum(rng.normal(0, 1, (n, 3)), axis=0)
    panel = _panel(close, ["A", "B", "C"])
    hold = 10
    strat = TSMomentum(lookback=40, vol_window=20, holding_period=hold)
    w = strat.target_weights(panel)
    for t in range(strat.min_history, n):
        if t % hold != 0:
            # Should equal the previous bar's row.
            pd.testing.assert_series_equal(w.iloc[t], w.iloc[t - 1], check_names=False)


def test_tsmom_handles_leading_nan_per_asset() -> None:
    """A 'late-listed' asset (leading NaN block) must not crash and must
    have zero weight while history is insufficient."""
    rng = np.random.default_rng(4)
    n = 300
    close = 100 + np.cumsum(rng.normal(0, 1, (n, 2)), axis=0)
    close[:80, 1] = np.nan  # B listed only after bar 80
    panel = _panel(close, ["A", "B"])
    strat = TSMomentum(lookback=60, vol_window=30, holding_period=5)
    w = strat.target_weights(panel)
    # B must have zero weight while it has <min_history bars of its own history.
    # (Note ``min_history`` counts non-NaN closes per column.)
    b_history = panel["B"].notna().astype(int).cumsum()
    b_ineligible = b_history < strat.min_history
    assert (w.loc[b_ineligible, "B"] == 0).all()


def test_tsmom_no_lookahead() -> None:
    """w[t] must be invariant to close[t+k] for all k > 0. Truncate the
    input and confirm the prefix of weights is identical."""
    rng = np.random.default_rng(5)
    n = 400
    close = 100 + np.cumsum(rng.normal(0, 1, (n, 3)), axis=0)
    panel_full = _panel(close, ["A", "B", "C"])
    panel_short = panel_full.iloc[:300]

    strat = TSMomentum(lookback=60, vol_window=30, holding_period=5)
    w_full = strat.target_weights(panel_full)
    w_short = strat.target_weights(panel_short)

    pd.testing.assert_frame_equal(
        w_full.iloc[:300].reset_index(drop=True),
        w_short.reset_index(drop=True),
        check_names=False,
    )


def test_tsmom_empty_panel_does_not_crash() -> None:
    """Zero-row panel returns a zero-row weights frame."""
    panel = pd.DataFrame(columns=["A", "B"], dtype=float)
    w = TSMomentum(lookback=10, vol_window=5).target_weights(panel)
    assert w.empty
    assert list(w.columns) == ["A", "B"]


def test_tsmom_constant_price_yields_zero_weight() -> None:
    """Constant price: trailing return is exactly 0 (not >0), so signal=0
    everywhere. Also vol=0, which would explode if we didn't mask it."""
    n = 200
    close = np.full((n, 2), 100.0)
    panel = _panel(close, ["A", "B"])
    w = TSMomentum(lookback=60, vol_window=30, holding_period=1).target_weights(panel)
    assert (w == 0).all().all()


def test_tsmom_runs_under_portfolio_engine() -> None:
    """Smoke test through the full multi-asset backtest pipeline."""
    from quant.backtest.portfolio_engine import PortfolioEngine

    rng = np.random.default_rng(6)
    n = 600
    close = 100 + np.cumsum(rng.normal(0, 1, (n, 4)), axis=0)
    panel = _panel(close, ["A", "B", "C", "D"])
    strat = TSMomentum(lookback=60, vol_window=30, holding_period=10)
    w = strat.target_weights(panel)
    engine = PortfolioEngine(init_cash=10_000.0, fees_bps=2.0, periods_per_year=252)
    res = engine.run(panel, w)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
