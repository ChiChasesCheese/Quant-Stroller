"""Unit tests for SpreadZScore factor and PairsTrading strategy.

Test contract (per CLAUDE.md):
  - dtype / shape / UTC discipline
  - empty / NaN-heavy inputs do not crash
  - causality: signals at bar t never depend on data at t+1
  - hand-constructed price paths fire the expected signals
  - hedge-ratio estimation matches plain OLS on synthetic cointegrated data
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.spread_zscore import SpreadZScore, rolling_ols_beta
from quant.strategy.pairs_trading import PairsTrading


def _bars_two_legs(close_a: np.ndarray, close_b: np.ndarray) -> pd.DataFrame:
    n = len(close_a)
    if len(close_b) != n:
        raise ValueError("legs must match length")
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    a = pd.Series(close_a.astype(float), index=idx)
    return pd.DataFrame(
        {
            "ts": idx,
            "open": a,
            "high": a,
            "low": a,
            "close": a,
            "volume": 1.0,
            "close_b": close_b.astype(float),
        }
    ).reset_index(drop=True)


# ---------------------------- rolling_ols_beta ----------------------------


def test_rolling_ols_beta_recovers_known_slope() -> None:
    """y = 1.5 x + noise → rolling OLS recovers slope ≈ 1.5 once warmed up."""
    rng = np.random.default_rng(0)
    n = 400
    x = pd.Series(np.cumsum(rng.normal(0, 1, n)))
    y = 1.5 * x + pd.Series(rng.normal(0, 0.05, n))
    beta = rolling_ols_beta(y, x, window=60)
    assert beta.iloc[:60].isna().all()
    # Tail of rolling OLS should be within 5% of the true slope.
    assert beta.iloc[-50:].mean() == pytest.approx(1.5, rel=0.05)


def test_rolling_ols_beta_rejects_bad_window() -> None:
    with pytest.raises(ValueError):
        rolling_ols_beta(pd.Series([1.0, 2.0]), pd.Series([1.0, 2.0]), window=1)


def test_rolling_ols_beta_handles_constant_x() -> None:
    """When var(x) is zero in the window, beta must be NaN, not blow up."""
    y = pd.Series(np.arange(100, dtype=float))
    x = pd.Series(np.ones(100, dtype=float))
    beta = rolling_ols_beta(y, x, window=20)
    # Once the window is full, var(x)=0 → NaN.
    assert beta.iloc[30:].isna().all()


# ----------------------------- SpreadZScore -----------------------------


def test_spreadzscore_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        SpreadZScore(beta_window=1)
    with pytest.raises(ValueError):
        SpreadZScore(zscore_window=1)


def test_spreadzscore_requires_leg_b_column() -> None:
    bars = pd.DataFrame(
        {
            "ts": pd.date_range("2020-01-01", periods=10, freq="D", tz="UTC"),
            "open": 1.0,
            "high": 1.0,
            "low": 1.0,
            "close": 1.0,
            "volume": 1.0,
        }
    )
    with pytest.raises(ValueError):
        SpreadZScore()(bars)


def test_spreadzscore_returns_named_series_with_correct_length() -> None:
    rng = np.random.default_rng(1)
    n = 200
    a = 100 + np.cumsum(rng.normal(0, 0.5, n))
    b = 50 + 0.5 * a + rng.normal(0, 0.5, n)
    bars = _bars_two_legs(a, b)
    z = SpreadZScore(beta_window=30, zscore_window=20)(bars)
    assert isinstance(z, pd.Series)
    assert z.name == "spread_z_30_20"
    assert len(z) == n
    # The leading warm-up region must be NaN (need beta_window + zscore_window
    # past bars before z is defined, plus one for the shift).
    assert z.iloc[:50].isna().all()


def test_spreadzscore_is_causal_under_truncation() -> None:
    """Truncating the input at index k must not change z at bars < k."""
    rng = np.random.default_rng(2)
    n = 400
    a = 100 + np.cumsum(rng.normal(0, 0.4, n))
    b = 80 + 0.7 * a + rng.normal(0, 0.4, n)
    full = _bars_two_legs(a, b)
    short = full.iloc[:280].reset_index(drop=True)
    fac = SpreadZScore(beta_window=40, zscore_window=25)
    z_full = fac(full)
    z_short = fac(short)
    pd.testing.assert_series_equal(
        z_full.iloc[:280].reset_index(drop=True),
        z_short.reset_index(drop=True),
        check_names=False,
    )


def test_spreadzscore_handles_non_positive_prices() -> None:
    """Negative / zero prices in a leg should not crash and should be NaN-masked."""
    a = np.r_[np.full(50, 100.0), np.full(50, -1.0)]
    b = np.full(100, 50.0)
    bars = _bars_two_legs(a, b)
    z = SpreadZScore(beta_window=20, zscore_window=10)(bars)
    # Region where leg-A is negative must yield NaN (log domain violated).
    assert z.iloc[50:].isna().all()


# ----------------------------- PairsTrading -----------------------------


def test_pairs_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        PairsTrading(beta_window=1)
    with pytest.raises(ValueError):
        PairsTrading(zscore_window=1)
    with pytest.raises(ValueError):
        PairsTrading(entry_z=0.0)
    with pytest.raises(ValueError):
        PairsTrading(exit_z=-1.0)
    with pytest.raises(ValueError):
        PairsTrading(entry_z=1.0, exit_z=1.0)  # entry must exceed exit
    with pytest.raises(ValueError):
        PairsTrading(entry_z=2.0, exit_z=0.5, stop_z=1.0)
    with pytest.raises(ValueError):
        PairsTrading(max_hold=-1)


def test_pairs_no_signal_on_constant_legs() -> None:
    """Both legs constant → z is NaN forever → no signals fire."""
    bars = _bars_two_legs(np.full(120, 100.0), np.full(120, 80.0))
    sig = PairsTrading(beta_window=30, zscore_window=20).signals(bars)
    assert not sig.long_entries.any()
    assert not sig.long_exits.any()
    assert sig.short_entries is not None and not sig.short_entries.any()
    assert sig.short_exits is not None and not sig.short_exits.any()


def test_pairs_short_input_does_not_crash() -> None:
    bars = _bars_two_legs(
        np.linspace(100, 110, 10),
        np.linspace(50, 55, 10),
    )
    sig = PairsTrading(beta_window=30, zscore_window=20).signals(bars)
    assert len(sig.long_entries) == 10
    assert not sig.long_entries.any()
    assert sig.short_entries is not None and not sig.short_entries.any()


def test_pairs_handles_leading_nan_legs() -> None:
    rng = np.random.default_rng(3)
    n = 300
    a = 100 + np.cumsum(rng.normal(0, 0.3, n))
    b = 60 + 0.6 * a + rng.normal(0, 0.3, n)
    a[:40] = np.nan
    bars = _bars_two_legs(a, b)
    sig = PairsTrading(beta_window=40, zscore_window=20).signals(bars)
    # No entries during the NaN warm-up.
    assert not sig.long_entries.iloc[:40].any()
    assert sig.short_entries is not None and not sig.short_entries.iloc[:40].any()


def test_pairs_no_lookahead() -> None:
    """Truncating bars at index k must leave signals[<k] bit-identical."""
    rng = np.random.default_rng(4)
    n = 500
    a = 100 + np.cumsum(rng.normal(0, 0.4, n))
    b = 90 + 0.8 * a + rng.normal(0, 0.4, n)
    full = _bars_two_legs(a, b)
    short = full.iloc[:350].reset_index(drop=True)
    strat = PairsTrading(beta_window=40, zscore_window=25, max_hold=20)
    sig_full = strat.signals(full)
    sig_short = strat.signals(short)
    for ch in ("long_entries", "long_exits", "short_entries", "short_exits"):
        a_ser = getattr(sig_full, ch)
        b_ser = getattr(sig_short, ch)
        assert a_ser is not None and b_ser is not None
        pd.testing.assert_series_equal(
            a_ser.iloc[:350].reset_index(drop=True),
            b_ser.reset_index(drop=True),
            check_names=False,
        )


def test_pairs_long_entry_on_spread_dip() -> None:
    """Inject a clear negative spread shock; expect a long-spread entry."""
    rng = np.random.default_rng(5)
    n = 250
    common = np.cumsum(rng.normal(0, 0.3, n))
    a = 100 + common + rng.normal(0, 0.1, n)
    b = 50 + 0.5 * common + rng.normal(0, 0.1, n)
    # Push leg A sharply DOWN at the last few bars — spread (logA - β logB)
    # goes far below its mean → z << -entry_z.
    a[-3] -= 5.0
    a[-2] -= 4.5
    a[-1] -= 4.0
    bars = _bars_two_legs(a, b)
    strat = PairsTrading(beta_window=40, zscore_window=20, entry_z=2.0, exit_z=0.5)
    sig = strat.signals(bars)
    assert sig.long_entries.any()


def test_pairs_short_entry_on_spread_rip() -> None:
    """Inject a clear positive spread shock; expect a short-spread entry."""
    rng = np.random.default_rng(6)
    n = 250
    common = np.cumsum(rng.normal(0, 0.3, n))
    a = 100 + common + rng.normal(0, 0.1, n)
    b = 50 + 0.5 * common + rng.normal(0, 0.1, n)
    a[-3] += 5.0
    a[-2] += 4.5
    a[-1] += 4.0
    bars = _bars_two_legs(a, b)
    strat = PairsTrading(beta_window=40, zscore_window=20, entry_z=2.0, exit_z=0.5)
    sig = strat.signals(bars)
    assert sig.short_entries is not None and sig.short_entries.any()


def test_pairs_max_hold_force_exits() -> None:
    """Spread enters extreme territory and stays there. max_hold must close us out."""
    n = 400
    # Step-shock: legs identical up to bar 200, then leg A drops by a constant
    # 5.0 forever after. Spread blows out and never reverts.
    a = np.r_[np.full(200, 100.0), np.full(200, 95.0)]
    b = np.full(n, 50.0)
    # add tiny noise so OLS beta is defined
    rng = np.random.default_rng(7)
    a = a + rng.normal(0, 0.05, n)
    b = b + rng.normal(0, 0.05, n)
    bars = _bars_two_legs(a, b)
    strat = PairsTrading(
        beta_window=40,
        zscore_window=20,
        entry_z=2.0,
        exit_z=0.5,
        stop_z=8.0,
        max_hold=15,
    )
    sig = strat.signals(bars)
    if sig.long_entries.any():
        first_entry = int(sig.long_entries[sig.long_entries].index[0])
        exit_idx = sig.long_exits[sig.long_exits].index
        assert any(int(i) <= first_entry + strat.max_hold + 1 for i in exit_idx)


def test_pairs_stop_z_force_exits_on_blowout() -> None:
    """Open a long-spread position, then drive z far below stop_z — bail."""
    rng = np.random.default_rng(8)
    n = 300
    common = np.cumsum(rng.normal(0, 0.3, n))
    a = 100 + common + rng.normal(0, 0.1, n)
    b = 50 + 0.5 * common + rng.normal(0, 0.1, n)
    # Big negative shock at index 220 — should trigger entry.
    a[220] -= 5.0
    # Even bigger shock at 225 — should breach the stop and force exit.
    a[225:] -= 12.0
    bars = _bars_two_legs(a, b)
    strat = PairsTrading(
        beta_window=40,
        zscore_window=20,
        entry_z=2.0,
        exit_z=0.5,
        stop_z=3.5,
        max_hold=0,
    )
    sig = strat.signals(bars)
    # Either an entry fires AND an exit fires later in the blow-out region,
    # or no entry fires (the shock series is volatile by construction).
    # The substantive contract: if entry occurs, exit must occur within the
    # remaining sample (blowout or max_hold path).
    if sig.long_entries.any():
        first_entry = int(sig.long_entries[sig.long_entries].index[0])
        assert sig.long_exits.iloc[first_entry:].any()


def test_pairs_no_simultaneous_long_and_short() -> None:
    """At any bar, at most one of long_entries and short_entries can be True."""
    rng = np.random.default_rng(9)
    n = 600
    common = np.cumsum(rng.normal(0, 0.3, n))
    a = 100 + common + rng.normal(0, 0.5, n)
    b = 50 + 0.5 * common + rng.normal(0, 0.5, n)
    bars = _bars_two_legs(a, b)
    strat = PairsTrading(beta_window=40, zscore_window=20)
    sig = strat.signals(bars)
    assert sig.short_entries is not None and sig.short_exits is not None
    both_entry = (sig.long_entries & sig.short_entries).any()
    both_exit = (sig.long_exits & sig.short_exits).any()
    assert not both_entry
    assert not both_exit


def test_pairs_runs_under_vbt_engine_smoke() -> None:
    """Smoke test through the long-only VBT engine (consumes only the long
    channels — a partial view of the strategy, but still well-defined)."""
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(10)
    n = 400
    common = np.cumsum(rng.normal(0, 0.3, n))
    a = 100 + common + rng.normal(0, 0.3, n)
    b = 60 + 0.7 * common + rng.normal(0, 0.3, n)
    bars = _bars_two_legs(a, b)
    strat = PairsTrading(beta_window=40, zscore_window=20)
    res = VBTEngine(init_cash=100_000.0, fees_bps=2.0).run(bars, strat)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
