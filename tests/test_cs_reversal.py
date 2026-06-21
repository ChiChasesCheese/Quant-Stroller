"""Unit tests for CSReversal cross-sectional short-horizon reversal.

Test contract (per CLAUDE.md):
  - Shape/dtype/UTC discipline of the weights DataFrame.
  - Empty / NaN-heavy / short inputs do not crash.
  - Causality: signals at bar t are invariant to data after t.
  - Mathematical correctness: against a hand-constructed price panel,
    the bottom-K losers are picked.
  - Argument validation.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.cs_reversal import CSReversal

# ----------------------------- helpers ---------------------------------


def _flat_panel(n_bars: int = 60, n_assets: int = 5, price: float = 100.0) -> pd.DataFrame:
    idx = pd.date_range("2020-01-01", periods=n_bars, freq="D", tz="UTC")
    cols = [f"A{i}" for i in range(n_assets)]
    return pd.DataFrame(price, index=idx, columns=cols, dtype=float)


def _random_uptrend_panel(
    n_bars: int = 400, n_assets: int = 5, seed: int = 0, drift: float = 0.0003
) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2020-01-01", periods=n_bars, freq="D", tz="UTC")
    cols = [f"A{i}" for i in range(n_assets)]
    # Log-normal random walk with positive drift so the trend filter is on.
    log_rets = rng.normal(drift, 0.01, (n_bars, n_assets))
    prices = 100.0 * np.exp(np.cumsum(log_rets, axis=0))
    return pd.DataFrame(prices, index=idx, columns=cols)


# --------------------------- arg validation ----------------------------


def test_cs_reversal_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        CSReversal(lookback=0)
    with pytest.raises(ValueError):
        CSReversal(bottom_k=0)
    with pytest.raises(ValueError):
        CSReversal(holding_period=0)
    with pytest.raises(ValueError):
        CSReversal(trend_window=1)
    with pytest.raises(ValueError):
        CSReversal(min_valid_history=0)


# --------------------------- shape / dtype -----------------------------


def test_cs_reversal_weights_shape_and_dtype() -> None:
    close = _random_uptrend_panel(400, 6, seed=1)
    strat = CSReversal(lookback=5, bottom_k=2, holding_period=5, trend_window=50)
    w = strat.target_weights(close)
    assert w.shape == close.shape
    assert list(w.columns) == list(close.columns)
    assert w.index.equals(close.index)
    # All-positive (long-only). NaNs filled to 0.
    assert (w.values >= 0).all()
    assert not w.isna().values.any()


def test_cs_reversal_row_sums_in_unit_interval() -> None:
    """Each row sums to 0 (flat) or 1 (fully invested in the loser bucket)."""
    close = _random_uptrend_panel(500, 8, seed=2)
    w = CSReversal(lookback=5, bottom_k=3, holding_period=5).target_weights(close)
    row_sums = w.sum(axis=1)
    # Allow tiny float noise.
    assert ((row_sums <= 1.0 + 1e-9) & (row_sums >= -1e-9)).all()
    # Selected rows should sum to exactly 1.0 (equal-weight inside bucket).
    selected = row_sums > 1e-9
    np.testing.assert_allclose(row_sums[selected].values, 1.0, atol=1e-9)


# --------------------------- edge cases -------------------------------


def test_cs_reversal_short_input_does_not_crash() -> None:
    close = _flat_panel(5, 4)
    w = CSReversal(lookback=5, bottom_k=2, holding_period=5, trend_window=200).target_weights(close)
    assert w.shape == close.shape
    # No reversal signal can fire with insufficient history.
    assert (w.values == 0.0).all()


def test_cs_reversal_constant_prices_no_signal() -> None:
    """All assets share an identical return = 0 → no meaningful rank
    differentiation, but the trend filter blocks entries (close == SMA,
    not strictly greater)."""
    close = _flat_panel(300, 5)
    w = CSReversal(lookback=5, bottom_k=2, trend_window=50, use_trend_filter=True).target_weights(
        close
    )
    # With trend filter on, no asset is strictly above its SMA on a flat
    # series, so no entries fire.
    assert (w.values == 0.0).all()


def test_cs_reversal_handles_leading_nan() -> None:
    """Leading NaNs (asset not yet listed) must not break the rank or the
    weight allocation."""
    close = _random_uptrend_panel(400, 4, seed=3)
    close.iloc[:60, 0] = np.nan  # asset A0 not listed in the first 60 bars
    w = CSReversal(lookback=5, bottom_k=2, holding_period=5, trend_window=50).target_weights(close)
    # While A0 is NaN, weight on it must be 0.
    assert (w.iloc[:60, 0] == 0.0).all()
    # The other assets can still trade.
    assert w.iloc[60:].sum().sum() > 0


# ----------------------- mathematical correctness ---------------------


def test_cs_reversal_picks_the_loser_with_filter_off() -> None:
    """Construct a panel where one asset clearly underperformed the others
    over the lookback window. With trend filter OFF, that asset must be in
    the bottom-K bucket."""
    n = 200
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    # 4 assets, all uptrending. We engineer A2 to drop sharply over the
    # last 5 bars while the others continue up.
    base = np.tile(np.linspace(100, 130, n).reshape(-1, 1), (1, 4))
    base[-5:, 2] *= np.linspace(1.0, 0.85, 5)  # A2 falls 15% over the last 5 bars
    close = pd.DataFrame(base, index=idx, columns=["A0", "A1", "A2", "A3"])

    strat = CSReversal(
        lookback=5, bottom_k=1, holding_period=1, use_trend_filter=False, min_valid_history=10
    )
    w = strat.target_weights(close)
    # On the last bar, A2 should be the only one in the bucket.
    assert w.iloc[-1, 2] == pytest.approx(1.0)
    assert (w.iloc[-1, [0, 1, 3]] == 0.0).all()


def test_cs_reversal_trend_filter_excludes_falling_knives() -> None:
    """An asset whose price is in a long-term downtrend should be excluded
    by the trend filter even if it is the largest short-horizon loser."""
    n = 400
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    # 3 assets uptrending, 1 in a steady downtrend (well below its SMA).
    up = np.linspace(100, 140, n)
    down = np.linspace(100, 60, n)  # A2 in long downtrend
    close = pd.DataFrame(
        {"A0": up + 0.0, "A1": up + 0.1, "A2": down, "A3": up + 0.2},
        index=idx,
    )
    strat = CSReversal(
        lookback=5,
        bottom_k=1,
        holding_period=1,
        use_trend_filter=True,
        trend_window=100,
        min_valid_history=10,
    )
    w = strat.target_weights(close)
    # A2 is the obvious "loser" by lookback return but must be excluded
    # by the trend filter at the final bar.
    assert w.iloc[-1, 2] == 0.0


def test_cs_reversal_holding_period_carries_weights() -> None:
    """Between rebalances, weights must remain constant (no drift)."""
    close = _random_uptrend_panel(300, 5, seed=4)
    strat = CSReversal(
        lookback=5, bottom_k=2, holding_period=5, trend_window=50, use_trend_filter=False
    )
    w = strat.target_weights(close)
    # Pick a rebalance bar near the end (well past the lookback window).
    # Rebalance happens at bar indices where (i % 5 == 0). Between them,
    # weights must be identical to the most recent rebalance.
    n = len(w)
    last_rebal = (n - 1) // 5 * 5
    for t in range(last_rebal + 1, n):
        np.testing.assert_array_equal(w.iloc[t].values, w.iloc[last_rebal].values)


# ----------------------------- causality ------------------------------


def test_cs_reversal_no_lookahead() -> None:
    """Weights at any bar t must be invariant to data after t."""
    close_full = _random_uptrend_panel(500, 6, seed=5)
    close_short = close_full.iloc[:350].copy()

    strat = CSReversal(
        lookback=5,
        bottom_k=2,
        holding_period=5,
        trend_window=100,
        use_trend_filter=True,
        min_valid_history=20,
    )
    w_full = strat.target_weights(close_full)
    w_short = strat.target_weights(close_short)

    pd.testing.assert_frame_equal(
        w_full.iloc[:350].reset_index(drop=True),
        w_short.reset_index(drop=True),
    )


# ----------------------- engine integration ---------------------------


def test_cs_reversal_runs_under_portfolio_engine() -> None:
    """Smoke test through the full multi-asset backtest pipeline."""
    from quant.backtest.portfolio_engine import PortfolioEngine

    close = _random_uptrend_panel(500, 6, seed=6)
    strat = CSReversal(
        lookback=5,
        bottom_k=2,
        holding_period=5,
        trend_window=100,
        use_trend_filter=False,  # off for the smoke test (random data has no real trend)
        min_valid_history=20,
    )
    w = strat.target_weights(close)
    res = PortfolioEngine(init_cash=100_000.0, fees_bps=5.0, periods_per_year=252).run(close, w)
    assert len(res.equity) == len(close)
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
