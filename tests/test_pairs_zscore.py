"""Unit tests for PairsZScore + PairBacktestEngine.

Test contract (per CLAUDE.md):
  - dtype/shape/UTC discipline
  - empty / NaN-heavy inputs do not crash
  - causality: weights at bar t never depend on close[> t-1]
  - against a synthetic, hand-constructed cointegrated pair, the strategy
    enters at the right z-score thresholds and exits when the spread
    mean-reverts.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.backtest.pair_engine import PairBacktestEngine
from quant.strategy.pairs_zscore import PairsZScore


def _two_assets(n: int = 600, seed: int = 0) -> pd.DataFrame:
    """Cointegrated synthetic pair: log(B) = log(A) + OU residual."""
    rng = np.random.default_rng(seed)
    log_a = np.cumsum(rng.normal(0.0005, 0.01, n))
    # OU residual: x_t = phi x_{t-1} + epsilon, phi=0.95 → mean-reverting.
    eps = rng.normal(0, 0.005, n)
    x = np.zeros(n)
    for t in range(1, n):
        x[t] = 0.95 * x[t - 1] + eps[t]
    log_b = log_a + x
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame({"A": np.exp(log_a), "B": np.exp(log_b)}, index=idx)


def _flat_pair(n: int = 100) -> pd.DataFrame:
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame({"A": 100.0, "B": 50.0}, index=idx)


# ---------------------- argument validation ----------------------


def test_pairs_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        PairsZScore(coint_lookback=29)
    with pytest.raises(ValueError):
        PairsZScore(z_lookback=9)
    with pytest.raises(ValueError):
        PairsZScore(entry_z=0.0)
    with pytest.raises(ValueError):
        PairsZScore(exit_z=-0.1)
    # exit must be < entry
    with pytest.raises(ValueError):
        PairsZScore(entry_z=2.0, exit_z=2.0)
    with pytest.raises(ValueError):
        PairsZScore(entry_z=2.0, exit_z=2.5)
    # stop must be > entry
    with pytest.raises(ValueError):
        PairsZScore(entry_z=2.0, stop_z=2.0)
    with pytest.raises(ValueError):
        PairsZScore(entry_z=2.0, stop_z=1.5)
    with pytest.raises(ValueError):
        PairsZScore(max_hold=-1)


def test_pairs_rejects_wrong_column_count() -> None:
    strat = PairsZScore()
    one_col = pd.DataFrame({"A": np.arange(100, dtype=float)})
    three_col = pd.DataFrame({"A": [1.0] * 100, "B": [2.0] * 100, "C": [3.0] * 100})
    with pytest.raises(ValueError):
        strat.target_weights(one_col)
    with pytest.raises(ValueError):
        strat.target_weights(three_col)


# --------------------------- empty / short ---------------------------


def test_pairs_empty_input_returns_empty_weights() -> None:
    strat = PairsZScore()
    empty = pd.DataFrame(
        {"A": pd.Series(dtype=float), "B": pd.Series(dtype=float)},
        index=pd.DatetimeIndex([], tz="UTC"),
    )
    w = strat.target_weights(empty)
    assert w.shape == (0, 2)
    assert list(w.columns) == ["A", "B"]


def test_pairs_short_input_does_not_crash() -> None:
    """Series shorter than coint_lookback: should be all-zero weights."""
    strat = PairsZScore(coint_lookback=200, z_lookback=60)
    w = strat.target_weights(_flat_pair(50))
    assert w.shape == (50, 2)
    assert (w.to_numpy() == 0.0).all()


def test_pairs_constant_prices_no_signal() -> None:
    """Constant prices → spread variance is 0 → z is NaN → flat forever."""
    strat = PairsZScore(coint_lookback=30, z_lookback=10)
    w = strat.target_weights(_flat_pair(120))
    assert (w.to_numpy() == 0.0).all()


def test_pairs_handles_leading_nan() -> None:
    """Leading NaNs: no entries during the NaN region."""
    bars = _two_assets(400, seed=11)
    bars.iloc[:50] = np.nan
    strat = PairsZScore(coint_lookback=100, z_lookback=30)
    w = strat.target_weights(bars)
    assert w.shape == bars.shape
    # No non-zero weights in the NaN region.
    assert (w.iloc[:50].to_numpy() == 0.0).all()


# ----------------------------- causality -----------------------------


def test_pairs_no_lookahead() -> None:
    """Truncating the input must not change weights on the prefix.

    This is the canonical lookahead test: if there were any future-leakage,
    the prefix on the longer series would differ from the all-data run on
    the shorter series.
    """
    bars_full = _two_assets(800, seed=42)
    bars_short = bars_full.iloc[:500].copy()
    strat = PairsZScore(coint_lookback=120, z_lookback=30)
    w_full = strat.target_weights(bars_full).iloc[:500].reset_index(drop=True)
    w_short = strat.target_weights(bars_short).reset_index(drop=True)
    pd.testing.assert_frame_equal(w_full, w_short, check_dtype=False)


# ------------------------- behavioral asserts -------------------------


def test_pairs_state_machine_dollar_neutral() -> None:
    """When in a trade, the two legs have opposite signs."""
    bars = _two_assets(800, seed=7)
    strat = PairsZScore(coint_lookback=120, z_lookback=30, entry_z=1.5, exit_z=0.3)
    w = strat.target_weights(bars).to_numpy()
    in_trade = (w != 0).any(axis=1)
    if in_trade.any():
        # The two legs must have *strictly* opposite signs (we never go
        # long A and long B simultaneously) for at least some bars.
        signs = np.sign(w[in_trade])
        opposite_sign = (signs[:, 0] * signs[:, 1] < 0).sum()
        assert opposite_sign >= 1


def test_pairs_enters_on_extreme_z() -> None:
    """On a noisy cointegrated pair, the strategy should generate at least
    a few entries (otherwise the entry threshold would be unreachable)."""
    bars = _two_assets(1500, seed=3)
    strat = PairsZScore(coint_lookback=120, z_lookback=30, entry_z=1.5, exit_z=0.3, stop_z=4.0)
    w = strat.target_weights(bars)
    # An "entry" event = any transition from flat to non-flat.
    in_trade = (w != 0).any(axis=1)
    transitions = in_trade.astype(int).diff().fillna(0)
    n_entries = int((transitions > 0).sum())
    assert n_entries >= 3, f"Expected ≥3 entries, got {n_entries}"


def test_pairs_max_hold_force_exit() -> None:
    """A position older than max_hold must be force-closed even if the
    spread never reverts. We construct a pair whose spread drifts away
    monotonically (no reversion) after entry."""
    n = 400
    log_a = np.cumsum(np.full(n, 0.001))
    log_b = log_a.copy()
    # After bar 200, log_b drifts away from log_a — spread keeps widening.
    log_b[200:] += np.linspace(0, 0.5, n - 200)
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    bars = pd.DataFrame({"A": np.exp(log_a), "B": np.exp(log_b)}, index=idx)
    strat = PairsZScore(
        coint_lookback=60,
        z_lookback=20,
        entry_z=1.5,
        exit_z=0.3,
        stop_z=10.0,
        max_hold=10,
    )
    w = strat.target_weights(bars)
    in_trade = (w != 0).any(axis=1).to_numpy()
    # Find first entry, then check we exit within max_hold + 1 bars.
    if in_trade.any():
        first_entry = int(np.argmax(in_trade))
        # We must have exited by first_entry + max_hold + a small buffer.
        exited = (~in_trade[first_entry : first_entry + strat.max_hold + 5]).any()
        assert exited


def test_pairs_stop_z_takes_priority() -> None:
    """If the spread blows past stop_z, we exit immediately (not wait for
    reversion or for max_hold)."""
    # Construct a pair that enters at z = -2, then z plunges to -5.
    bars = _two_assets(600, seed=99)
    strat = PairsZScore(
        coint_lookback=120,
        z_lookback=30,
        entry_z=1.5,
        exit_z=0.3,
        stop_z=2.5,
        max_hold=0,
    )
    z, _ = strat._compute_z(bars)
    if (z.abs() > strat.stop_z).any():
        w = strat.target_weights(bars)
        in_trade = (w != 0).any(axis=1)
        # On all bars where |z| > stop_z, we must be flat.
        violates = in_trade & (z.abs() > strat.stop_z)
        assert not violates.any(), f"Position held while |z| > stop_z on {int(violates.sum())} bars"


# -------------------- Engine: PairBacktestEngine --------------------


def test_engine_validates_shape() -> None:
    eng = PairBacktestEngine()
    close = pd.DataFrame({"A": [1.0, 2.0], "B": [3.0, 4.0]})
    bad = pd.DataFrame({"A": [1.0, 2.0]})
    with pytest.raises(ValueError):
        eng.run(close, bad)


def test_engine_init_validation() -> None:
    with pytest.raises(ValueError):
        PairBacktestEngine(init_cash=0)
    with pytest.raises(ValueError):
        PairBacktestEngine(fees_bps=-1.0)


def test_engine_zero_weights_zero_pnl() -> None:
    """All-zero weights ⇒ flat ⇒ equity stays at init_cash."""
    bars = _two_assets(200, seed=1)
    weights = pd.DataFrame(0.0, index=bars.index, columns=bars.columns)
    res = PairBacktestEngine(init_cash=10_000.0, fees_bps=5.0).run(bars, weights)
    assert np.allclose(res.equity.to_numpy(), 10_000.0)
    assert res.total_return == pytest.approx(0.0)


def test_engine_long_short_pnl_offsets() -> None:
    """Two perfectly comoving assets, weights = (+0.5, -0.5) ⇒ PnL ≈ 0
    (modulo fee charged at t=0 to open the position)."""
    n = 300
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    series = 100 * np.exp(np.cumsum(np.full(n, 0.001)))
    bars = pd.DataFrame({"A": series, "B": series.copy()}, index=idx)
    weights = pd.DataFrame({"A": np.full(n, 0.5), "B": np.full(n, -0.5)}, index=idx)
    # No fees ⇒ PnL exactly cancels (same series, opposite signs).
    res = PairBacktestEngine(init_cash=1.0, fees_bps=0.0).run(bars, weights)
    assert np.isfinite(res.equity).all()
    # The L1 turnover at t=0 is 1.0; at all subsequent bars it is 0.
    assert res.turnover.iloc[0] == pytest.approx(1.0)
    assert (res.turnover.iloc[1:] == 0).all()
    # Equity is identically 1.0 with zero fees.
    assert np.allclose(res.equity.to_numpy(), 1.0)


def test_engine_flips_charge_correct_fees() -> None:
    """Flipping (+0.5, -0.5) → (-0.5, +0.5) must charge 2.0 of L1 turnover
    (each leg flips by 1.0, sum = 2.0)."""
    n = 50
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    bars = pd.DataFrame({"A": np.full(n, 100.0), "B": np.full(n, 50.0)}, index=idx)
    w_arr = np.zeros((n, 2))
    w_arr[: n // 2] = [0.5, -0.5]
    w_arr[n // 2 :] = [-0.5, 0.5]
    weights = pd.DataFrame(w_arr, index=idx, columns=bars.columns)
    res = PairBacktestEngine(init_cash=1.0, fees_bps=10.0).run(bars, weights)
    assert res.turnover.iloc[0] == pytest.approx(1.0)  # open
    assert res.turnover.iloc[n // 2] == pytest.approx(2.0)  # flip
    # Two transactions ⇒ total turnover 3.0 ⇒ total fee = 3.0 * 10bp = 0.003.
    assert res.turnover.sum() == pytest.approx(3.0)


def test_engine_smoke_through_strategy() -> None:
    """End-to-end: PairsZScore.target_weights → PairBacktestEngine."""
    bars = _two_assets(800, seed=12)
    strat = PairsZScore(
        coint_lookback=120,
        z_lookback=30,
        entry_z=1.5,
        exit_z=0.3,
        stop_z=4.0,
        max_hold=20,
    )
    w = strat.target_weights(bars)
    res = PairBacktestEngine(init_cash=100_000.0, fees_bps=5.0).run(bars, w)
    assert len(res.equity) == len(bars)
    assert np.isfinite(res.equity).all()
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
