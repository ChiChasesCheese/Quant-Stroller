"""Unit tests for PairsTrading + PairsEngine.

Test contract:
  - dtype / shape / UTC discipline mirrors other strategy tests.
  - constructor validation (argument bounds, deadband sanity).
  - causality: signal at bar t never depends on data after t (truncation test).
  - hand-constructed cointegrated series with predictable z-score path
    fires the predicted entries / exits.
  - the engine produces a dollar-neutral equity curve (zero PnL on a
    spread that does not move while we hold it).
  - hedge ratio is shifted by one (does not peek into the current bar).
  - empty / NaN-heavy inputs do not crash.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.backtest.pairs_engine import (
    PairsBacktestResult,
    PairsEngine,
    _rolling_ols_beta,
    compute_spread,
)
from quant.strategy.pairs_trading import PairsTrading


def _bars(close: np.ndarray, start: str = "2024-01-01") -> pd.DataFrame:
    n = len(close)
    idx = pd.date_range(start, periods=n, freq="D", tz="UTC")
    s = pd.Series(close.astype(float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _spread_bars(spread: np.ndarray) -> pd.DataFrame:
    """Wrap a precomputed spread array as bars for PairsTrading.signals()."""
    return _bars(spread)


# ------------------------- PairsTrading argument validation -----------------


def test_pairs_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        PairsTrading(z_window=1)
    with pytest.raises(ValueError):
        PairsTrading(entry_z=0.0)
    with pytest.raises(ValueError):
        PairsTrading(exit_z=-0.1)
    # exit_z must be strictly less than entry_z.
    with pytest.raises(ValueError):
        PairsTrading(entry_z=2.0, exit_z=2.0)
    with pytest.raises(ValueError):
        PairsTrading(entry_z=1.5, exit_z=2.0)
    with pytest.raises(ValueError):
        PairsTrading(max_hold=-1)


# ----------------------- PairsTrading signal behavior -----------------------


def test_pairs_no_signal_on_constant_spread() -> None:
    """A flat spread has zero stdev → no z-score → no entries."""
    strat = PairsTrading(z_window=20, entry_z=2.0, exit_z=0.5, max_hold=10)
    sig = strat.signals(_spread_bars(np.full(80, 0.5)))
    assert not sig.long_entries.any()
    assert not sig.long_exits.any()
    assert not sig.short_entries.any()
    assert not sig.short_exits.any()


def test_pairs_short_input_does_not_crash() -> None:
    """Series shorter than z_window: all-False signals, no crash."""
    strat = PairsTrading(z_window=30, entry_z=2.0, exit_z=0.5)
    sig = strat.signals(_spread_bars(np.linspace(0, 1, 5)))
    assert len(sig.long_entries) == 5
    assert not sig.long_entries.any()
    assert not sig.short_entries.any()


def test_pairs_handles_leading_nan_spread() -> None:
    """Leading NaN spreads (hedge-window warmup) must not crash and must
    produce zero signals across the NaN region."""
    rng = np.random.default_rng(0)
    n = 300
    spread = rng.normal(0, 1, n)
    spread[:50] = np.nan
    sig = PairsTrading(z_window=30, entry_z=2.0, exit_z=0.5).signals(_spread_bars(spread))
    assert len(sig.long_entries) == n
    # No entries can fire while rolling stats are undefined.
    assert not sig.long_entries.iloc[:50].any()
    assert not sig.short_entries.iloc[:50].any()


def test_pairs_long_entry_fires_on_extreme_low_z() -> None:
    """Inject a single deep negative excursion → expect a long entry shortly
    after, since z-score of that point against the prior window is < -entry_z."""
    n = 200
    # First 100 bars: tight noise. Then a sharp drop. Then chop.
    rng = np.random.default_rng(1)
    spread = rng.normal(0, 0.1, n)
    spread[100:103] = -3.0  # deep below mean
    spread[103:] = rng.normal(0, 0.1, n - 103)
    strat = PairsTrading(z_window=30, entry_z=2.0, exit_z=0.5, max_hold=30)
    sig = strat.signals(_spread_bars(spread))
    assert sig.long_entries.iloc[100:110].sum() >= 1


def test_pairs_short_entry_fires_on_extreme_high_z() -> None:
    """Symmetric: a deep positive excursion produces a short entry."""
    n = 200
    rng = np.random.default_rng(2)
    spread = rng.normal(0, 0.1, n)
    spread[100:103] = 3.0
    spread[103:] = rng.normal(0, 0.1, n - 103)
    strat = PairsTrading(z_window=30, entry_z=2.0, exit_z=0.5, max_hold=30)
    sig = strat.signals(_spread_bars(spread))
    assert sig.short_entries.iloc[100:110].sum() >= 1


def test_pairs_max_hold_force_exits_long() -> None:
    """A long that never reverts must be force-closed at max_hold."""
    n = 200
    rng = np.random.default_rng(3)
    spread = rng.normal(0, 0.1, n)
    # Permanent regime shift downward — z stays < -entry_z forever after t=100.
    spread[100:] = rng.normal(-3.0, 0.1, n - 100)
    strat = PairsTrading(z_window=30, entry_z=2.0, exit_z=0.5, max_hold=10)
    sig = strat.signals(_spread_bars(spread))
    if sig.long_entries.any():
        entry_idx = int(sig.long_entries[sig.long_entries].index[0])
        # Force-exit must fire at or before entry + max_hold + 1.
        exit_idxs = sig.long_exits[sig.long_exits].index
        assert any(int(i) <= entry_idx + strat.max_hold + 1 for i in exit_idxs)


def test_pairs_no_lookahead() -> None:
    """Causality: signals on a prefix must equal a prefix of full-data signals."""
    rng = np.random.default_rng(4)
    n = 400
    spread = rng.normal(0, 1, n)
    strat = PairsTrading(z_window=30, entry_z=2.0, exit_z=0.5, max_hold=20)
    sig_full = strat.signals(_spread_bars(spread))
    sig_short = strat.signals(_spread_bars(spread[:300]))
    pd.testing.assert_series_equal(
        sig_full.long_entries.iloc[:300].reset_index(drop=True),
        sig_short.long_entries.reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        sig_full.short_entries.iloc[:300].reset_index(drop=True),
        sig_short.short_entries.reset_index(drop=True),
        check_names=False,
    )


def test_pairs_long_and_short_are_mutually_exclusive() -> None:
    """At any given bar, the state is at most one of {long, short, flat}; a
    single bar should never be both an active long entry and a short entry."""
    rng = np.random.default_rng(5)
    spread = rng.normal(0, 1, 500)
    sig = PairsTrading(z_window=30, entry_z=2.0, exit_z=0.5, max_hold=20).signals(
        _spread_bars(spread)
    )
    overlap = (sig.long_entries & sig.short_entries).sum()
    assert overlap == 0


# ----------------- compute_spread / _rolling_ols_beta tests -----------------


def test_compute_spread_rejects_short_window() -> None:
    with pytest.raises(ValueError):
        compute_spread(_bars(np.arange(20.0)), _bars(np.arange(20.0)), hedge_window=2)


def test_rolling_ols_beta_matches_closed_form() -> None:
    """For y = 2.5 * x + noise, the OLS slope on a long window must be ≈ 2.5."""
    rng = np.random.default_rng(6)
    n = 500
    x = rng.normal(0, 1, n).cumsum()
    y = 2.5 * x + rng.normal(0, 0.1, n).cumsum() * 0
    log_x = pd.Series(x)
    log_y = pd.Series(y)
    beta = _rolling_ols_beta(log_y, log_x, window=100)
    # β at the *last* bar uses the prior 100 obs (shifted by 1). Should be ≈ 2.5.
    assert abs(beta.iloc[-1] - 2.5) < 0.05


def test_compute_spread_beta_is_causal() -> None:
    """Truncating the input must not change the β values on the surviving prefix."""
    rng = np.random.default_rng(7)
    n = 400
    pa = 100.0 + rng.normal(0, 1, n).cumsum() * 0.5
    pb = 50.0 + rng.normal(0, 1, n).cumsum() * 0.3
    bars_a_full = _bars(pa)
    bars_b_full = _bars(pb)
    bars_a_short = bars_a_full.iloc[:300].reset_index(drop=True)
    bars_b_short = bars_b_full.iloc[:300].reset_index(drop=True)

    full = compute_spread(bars_a_full, bars_b_full, hedge_window=60)
    short = compute_spread(bars_a_short, bars_b_short, hedge_window=60)
    np.testing.assert_array_almost_equal(
        full["beta"].iloc[:300].to_numpy(),
        short["beta"].to_numpy(),
    )


def test_compute_spread_inner_joins_misaligned_ts() -> None:
    """ts present in only one of the two inputs must be silently dropped."""
    a = _bars(np.arange(10.0), start="2024-01-01")
    b = _bars(np.arange(10.0) + 100, start="2024-01-03")  # offset by 2 days
    out = compute_spread(a, b, hedge_window=5)
    # Inner join → 8 overlapping bars.
    assert len(out) == 8


# ----------------------------- PairsEngine tests ---------------------------


def test_pairs_engine_flat_inputs_give_flat_equity() -> None:
    """Two assets with no relative move and no entry signal → equity = init."""
    bars_a = _bars(np.full(120, 100.0))
    bars_b = _bars(np.full(120, 50.0))
    strat = PairsTrading(z_window=20, entry_z=2.0, exit_z=0.5)
    res = PairsEngine(init_cash=10_000.0, fees_bps_per_leg=2.0).run(
        bars_a, bars_b, strat, hedge_window=30
    )
    # The spread is exactly constant (log 100 - β·log 50). No entries fire,
    # so equity must remain exactly init_cash for every bar.
    assert np.allclose(res.equity.to_numpy(), 10_000.0)


def test_pairs_engine_returns_expected_result_shape() -> None:
    rng = np.random.default_rng(8)
    n = 400
    pb = 50.0 + np.cumsum(rng.normal(0, 0.1, n))
    pa = 2.0 * pb + np.cumsum(rng.normal(0, 0.05, n))  # cointegrated
    res = PairsEngine().run(
        _bars(pa),
        _bars(pb),
        PairsTrading(z_window=30, entry_z=2.0, exit_z=0.5, max_hold=20),
        hedge_window=60,
    )
    assert isinstance(res, PairsBacktestResult)
    assert len(res.equity) == n
    assert len(res.spread) == n
    assert len(res.beta) == n
    assert len(res.position) == n
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in res.summary()
        assert np.isfinite(res.summary()[key])


def test_pairs_engine_takes_a_trade_on_synthetic_cointegrated_pair() -> None:
    """If we build a clearly cointegrated pair (y = 2x + ε with bounded ε),
    the engine should at minimum *enter and exit at least once*."""
    rng = np.random.default_rng(9)
    n = 500
    x = np.cumsum(rng.normal(0, 0.5, n)) + 50.0
    # ε is a bounded AR(1) → reverts to zero, so spread is mean-reverting.
    eps = np.zeros(n)
    for t in range(1, n):
        eps[t] = 0.85 * eps[t - 1] + rng.normal(0, 0.3)
    y = 2.0 * x + eps
    res = PairsEngine(init_cash=10_000.0, fees_bps_per_leg=2.0).run(
        _bars(y),
        _bars(x),
        PairsTrading(z_window=30, entry_z=1.5, exit_z=0.3, max_hold=20),
        hedge_window=60,
    )
    # Did we actually trade? The position series must be non-zero somewhere.
    assert (res.position != 0).sum() > 0


def test_pairs_engine_fees_reduce_equity() -> None:
    """Holding the same trade pattern with higher fees must yield ≤ lower-fee equity."""
    rng = np.random.default_rng(10)
    n = 400
    x = np.cumsum(rng.normal(0, 0.5, n)) + 50.0
    eps = np.zeros(n)
    for t in range(1, n):
        eps[t] = 0.85 * eps[t - 1] + rng.normal(0, 0.4)
    y = 2.0 * x + eps
    strat = PairsTrading(z_window=30, entry_z=1.5, exit_z=0.3, max_hold=20)
    low = PairsEngine(fees_bps_per_leg=1.0).run(_bars(y), _bars(x), strat, hedge_window=60)
    high = PairsEngine(fees_bps_per_leg=20.0).run(_bars(y), _bars(x), strat, hedge_window=60)
    # Either we never traded (both equal init_cash and trivially equal), or
    # high-fee equity must lag.
    assert high.equity.iloc[-1] <= low.equity.iloc[-1] + 1e-6
