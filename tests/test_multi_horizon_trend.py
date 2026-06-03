"""Unit tests for MultiHorizonTrend.

Test contract (per CLAUDE.md):
  - parameter validation
  - dtype/shape/UTC discipline
  - empty / short / NaN-heavy inputs do not crash
  - causality: signal at bar t is invariant to bars after t
  - against a hand-constructed price path, entries and exits fire only
    when the multi-horizon agreement gate AND the Chandelier-ATR rule
    say they must.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.multi_horizon_trend import MultiHorizonTrend

# -------------------------- helpers --------------------------


def _flat_bars(n: int = 300, price: float = 100.0) -> pd.DataFrame:
    idx = pd.date_range("2019-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(price, index=idx, dtype=float)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _bars_from_close(close: np.ndarray) -> pd.DataFrame:
    n = len(close)
    idx = pd.date_range("2019-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(close.astype(float), index=idx)
    # Synthesize a 1% intraday range so ATR is non-zero; this matches
    # how real OHLC data behaves and lets the chandelier stop be tested.
    high = s * 1.005
    low = s * 0.995
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": high, "low": low, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


# -------------------------- parameter validation --------------------------


def test_rejects_misordered_windows() -> None:
    with pytest.raises(ValueError):
        MultiHorizonTrend(short_window=63, mid_window=21, long_window=126)
    with pytest.raises(ValueError):
        MultiHorizonTrend(short_window=21, mid_window=126, long_window=63)
    with pytest.raises(ValueError):
        MultiHorizonTrend(short_window=21, mid_window=21, long_window=126)


def test_rejects_degenerate_short_window() -> None:
    with pytest.raises(ValueError):
        MultiHorizonTrend(short_window=1, mid_window=63, long_window=126)


def test_rejects_bad_atr_args() -> None:
    with pytest.raises(ValueError):
        MultiHorizonTrend(atr_window=1)
    with pytest.raises(ValueError):
        MultiHorizonTrend(atr_mult=0.0)
    with pytest.raises(ValueError):
        MultiHorizonTrend(atr_mult=-1.0)


# -------------------------- shape / dtype --------------------------


def test_signals_align_with_bars() -> None:
    bars = _flat_bars(200)
    sig = MultiHorizonTrend(short_window=21, mid_window=63, long_window=126).signals(bars)
    assert len(sig.long_entries) == 200
    assert len(sig.long_exits) == 200
    assert sig.long_entries.dtype == bool
    assert sig.long_exits.dtype == bool


def test_flat_series_no_signal() -> None:
    """Constant price → all horizon returns are 0, gate is False → no entry."""
    sig = MultiHorizonTrend().signals(_flat_bars(400))
    assert not sig.long_entries.any()
    assert not sig.long_exits.any()


def test_short_input_does_not_crash() -> None:
    """Series shorter than long_window → all signals False, no exception."""
    strat = MultiHorizonTrend(short_window=21, mid_window=63, long_window=126)
    sig = strat.signals(_flat_bars(50))
    assert len(sig.long_entries) == 50
    assert not sig.long_entries.any()


def test_handles_leading_nan() -> None:
    """Leading NaN closes (asset-not-listed pattern) must not crash."""
    rng = np.random.default_rng(0)
    n = 500
    close = 100 + np.cumsum(rng.normal(0.02, 1.0, n))
    close[:80] = np.nan
    bars = _bars_from_close(close)
    sig = MultiHorizonTrend(short_window=21, mid_window=63, long_window=126).signals(bars)
    assert len(sig.long_entries) == n
    # No entries during the NaN region (gate values are NaN there → False)
    assert not sig.long_entries.iloc[:80].any()


# -------------------------- gate semantics --------------------------


def test_gate_requires_all_horizons_positive() -> None:
    """A path with 1m up but 3m down should produce zero entries."""
    # Build a price path: long downtrend (~400 bars), then short rally (~30 bars).
    # 21-bar return at the end is positive but the 63 / 126 returns are still
    # strongly negative — gate must remain closed.
    down = np.linspace(200, 100, 400)
    up = np.linspace(100, 115, 30)
    close = np.r_[down, up]
    bars = _bars_from_close(close)
    sig = MultiHorizonTrend(short_window=21, mid_window=63, long_window=126).signals(bars)
    assert sig.long_entries.sum() == 0


def test_gate_opens_when_all_horizons_positive() -> None:
    """A sustained uptrend of >= 6 months must fire at least one entry."""
    # Steady upward drift over 400 bars: all three lookback returns are
    # positive once enough history has accumulated. Add tiny noise so ATR
    # is finite and the gate isn't degenerate.
    rng = np.random.default_rng(1)
    close = 100 + np.linspace(0, 80, 400) + rng.normal(0, 0.2, 400)
    bars = _bars_from_close(close)
    sig = MultiHorizonTrend(short_window=21, mid_window=63, long_window=126).signals(bars)
    assert sig.long_entries.sum() >= 1


def test_regime_flip_exit_opt_in() -> None:
    """With ``regime_exit=True``, gate flipping must force an exit even when
    the chandelier is unreachable. With the default ``regime_exit=False``,
    gate flipping alone does NOT exit — only chandelier does."""
    # 400 bars up (entry fires), then 200 bars down (gate flips negative).
    rng = np.random.default_rng(2)
    up = 100 + np.linspace(0, 80, 400) + rng.normal(0, 0.2, 400)
    down = up[-1] + np.linspace(0, -120, 200) + rng.normal(0, 0.2, 200)
    close = np.r_[up, down]
    bars = _bars_from_close(close)

    # Huge ATR mult disables the chandelier path. With opt-in regime exit ON,
    # we must see an exit (only the regime path can produce one).
    sig_on = MultiHorizonTrend(
        short_window=21,
        mid_window=63,
        long_window=126,
        atr_mult=1000.0,
        regime_exit=True,
    ).signals(bars)
    assert sig_on.long_entries.sum() >= 1
    assert sig_on.long_exits.sum() >= 1

    # With regime exit OFF (default) and chandelier disabled, we should
    # never exit — the strategy holds through the entire downtrend.
    sig_off = MultiHorizonTrend(
        short_window=21,
        mid_window=63,
        long_window=126,
        atr_mult=1000.0,
        regime_exit=False,
    ).signals(bars)
    assert sig_off.long_entries.sum() >= 1
    assert sig_off.long_exits.sum() == 0


def test_chandelier_exit_on_drawdown() -> None:
    """After entry, a steep drop that exceeds atr_mult * ATR_at_entry must
    trigger the chandelier exit, even if the multi-horizon gate hasn't
    flipped yet (3M/6M returns still positive after a single sharp day)."""
    # Build a strong uptrend (so the gate opens), then a single ~10%
    # gap-down that is much larger than the entry-day ATR (~ 1% x close).
    rng = np.random.default_rng(3)
    n_up = 400
    base = np.linspace(100, 200, n_up) + rng.normal(0, 0.15, n_up)
    # 10 bars of tiny chop so we are clearly in a long position
    chop = base[-1] + rng.normal(0, 0.1, 10)
    # Now a sharp drawdown of 12% -- far in excess of 3 x 1% ATR
    drop = np.full(20, chop[-1] * 0.88) + rng.normal(0, 0.05, 20)
    close = np.r_[base, chop, drop]
    bars = _bars_from_close(close)
    sig = MultiHorizonTrend(short_window=21, mid_window=63, long_window=126, atr_mult=3.0).signals(
        bars
    )
    assert sig.long_entries.sum() >= 1
    assert sig.long_exits.sum() >= 1
    # Critically, the gate is NOT yet broken — 3m/6m returns are still
    # positive immediately after the single sharp day. So the exit must
    # have been the chandelier rule, not regime-flip. Sanity check: the
    # exit timestamp comes from inside the ``drop`` block.
    first_exit = int(sig.long_exits[sig.long_exits].index[0])
    assert first_exit >= n_up + 10
    assert first_exit < n_up + 10 + 20


def test_chandelier_wider_atr_holds_longer() -> None:
    """A larger ATR multiplier should hold positions through more noise
    (i.e. produce fewer exit events on the same path)."""
    rng = np.random.default_rng(4)
    # Uptrend with significant intraday noise so chandelier matters.
    close = 100 + np.linspace(0, 60, 600) + rng.normal(0, 1.0, 600)
    bars = _bars_from_close(close)
    tight = MultiHorizonTrend(
        short_window=21, mid_window=63, long_window=126, atr_mult=1.5
    ).signals(bars)
    wide = MultiHorizonTrend(short_window=21, mid_window=63, long_window=126, atr_mult=5.0).signals(
        bars
    )
    # Wider stop ⇒ at most as many exits, typically fewer.
    assert wide.long_exits.sum() <= tight.long_exits.sum()


# -------------------------- causality --------------------------


def test_no_lookahead() -> None:
    """Truncating the bars must yield a bit-identical prefix of signals."""
    rng = np.random.default_rng(5)
    n = 700
    close = 100 + np.cumsum(rng.normal(0.05, 0.8, n))
    bars_full = _bars_from_close(close)
    bars_short = bars_full.iloc[:500].reset_index(drop=True)

    strat = MultiHorizonTrend(short_window=21, mid_window=63, long_window=126)
    sig_full = strat.signals(bars_full)
    sig_short = strat.signals(bars_short)

    pd.testing.assert_series_equal(
        sig_full.long_entries.iloc[:500].reset_index(drop=True),
        sig_short.long_entries.reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        sig_full.long_exits.iloc[:500].reset_index(drop=True),
        sig_short.long_exits.reset_index(drop=True),
        check_names=False,
    )


# -------------------------- engine integration --------------------------


def test_runs_under_vbt_engine() -> None:
    """Smoke test through the full single-asset backtest pipeline."""
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(6)
    n = 800
    close = 100 + np.cumsum(rng.normal(0.05, 0.8, n))
    bars = _bars_from_close(close)
    strat = MultiHorizonTrend(short_window=21, mid_window=63, long_window=126)
    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(bars, strat)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
