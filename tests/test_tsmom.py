"""Unit tests for TSMomentum.

Test contract (per CLAUDE.md):
  - dtype / shape / UTC discipline
  - empty / NaN-heavy inputs do not crash
  - constructor argument validation
  - causality: position[:N] is invariant to bars after index N
  - against hand-constructed price paths, the sign-of-return and inverse-
    vol sizing behaviour matches the documented formula
  - smoke test through the existing VBTEngine in long-only mode
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.tsmom import TSMomentum


def _bars_from_close(close: np.ndarray) -> pd.DataFrame:
    """Build a minimal bars DataFrame with UTC tz-aware ts and OHLC=close."""
    n = len(close)
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(close.astype(float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _flat_bars(n: int = 60, price: float = 100.0) -> pd.DataFrame:
    return _bars_from_close(np.full(n, price))


# --------------------------- constructor tests ---------------------------


def test_tsmom_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TSMomentum(lookback=1)
    with pytest.raises(ValueError):
        TSMomentum(vol_window=1)
    with pytest.raises(ValueError):
        TSMomentum(target_vol=0.0)
    with pytest.raises(ValueError):
        TSMomentum(max_leverage=0.0)
    with pytest.raises(ValueError):
        TSMomentum(periods_per_year=0)


def test_tsmom_name_encodes_config() -> None:
    s1 = TSMomentum(lookback=63, vol_window=20, target_vol=0.1, max_leverage=2.0)
    assert "tsmom_63_20" in s1.name
    assert "ls" in s1.name  # long-short
    s2 = TSMomentum(lookback=252, allow_short=False)
    assert s2.name.endswith("lo")  # long-only


# --------------------------- empty / NaN tests ---------------------------


def test_tsmom_empty_input() -> None:
    """Zero-length input must not crash and must return an empty Series."""
    bars = _bars_from_close(np.array([], dtype=float))
    pos = TSMomentum().compute_position(bars)
    assert isinstance(pos, pd.Series)
    assert len(pos) == 0


def test_tsmom_short_input_no_signal() -> None:
    """Series shorter than the lookback + vol_window must produce all zeros."""
    pos = TSMomentum(lookback=50, vol_window=20).compute_position(_flat_bars(30))
    assert len(pos) == 30
    assert (pos == 0.0).all()


def test_tsmom_constant_price_zero_position() -> None:
    """A perfectly constant price has zero realized vol -> 0 position
    (division shielded). Also zero trailing return -> sign(0) is treated
    as 0 so no signal fires."""
    bars = _flat_bars(400)
    pos = TSMomentum(lookback=252, vol_window=60).compute_position(bars)
    assert len(pos) == 400
    assert (pos == 0.0).all()


def test_tsmom_handles_leading_nan() -> None:
    """Leading NaN closes (asset-not-listed pattern) must not crash and must
    produce no signal during the NaN region."""
    rng = np.random.default_rng(1)
    n = 600
    close = 100.0 + np.cumsum(rng.normal(0, 1, n))
    close[:80] = np.nan
    bars = _bars_from_close(close)
    pos = TSMomentum(lookback=252, vol_window=60).compute_position(bars)
    assert len(pos) == n
    # During the NaN region no signal can be computed.
    assert (pos.iloc[:80] == 0.0).all()


# --------------------------- sign-of-return tests ---------------------------


def test_tsmom_long_on_uptrend() -> None:
    """A clean uptrend with realized vol -> long position, sign +1."""
    rng = np.random.default_rng(2)
    n = 600
    # Up-drift + noise: 12-month return is unambiguously positive.
    close = 100.0 + np.linspace(0, 80, n) + rng.normal(0, 0.5, n)
    bars = _bars_from_close(close)
    strat = TSMomentum(lookback=252, vol_window=60, target_vol=0.15)
    pos = strat.compute_position(bars)
    # By the time we have a full lookback + vol_window of warmup, the
    # position should be strictly positive.
    warm = 252 + 60 + 5
    assert (pos.iloc[warm:] > 0).all()
    # And capped at max_leverage = 1.0.
    assert pos.max() <= 1.0 + 1e-12


def test_tsmom_short_on_downtrend() -> None:
    """A clean downtrend → short position (sign -1) when allow_short=True."""
    rng = np.random.default_rng(3)
    n = 600
    close = 200.0 - np.linspace(0, 120, n) + rng.normal(0, 0.5, n)
    bars = _bars_from_close(close)
    strat = TSMomentum(lookback=252, vol_window=60, target_vol=0.15, allow_short=True)
    pos = strat.compute_position(bars)
    warm = 252 + 60 + 5
    # After warmup, positions are all negative (short).
    assert (pos.iloc[warm:] < 0).all()
    # Floor at -max_leverage.
    assert pos.min() >= -1.0 - 1e-12


def test_tsmom_long_only_flat_on_downtrend() -> None:
    """With allow_short=False, a downtrend leaves position at 0 (flat)."""
    rng = np.random.default_rng(4)
    n = 600
    close = 200.0 - np.linspace(0, 120, n) + rng.normal(0, 0.5, n)
    bars = _bars_from_close(close)
    strat = TSMomentum(lookback=252, vol_window=60, allow_short=False)
    pos = strat.compute_position(bars)
    warm = 252 + 60 + 5
    # Long-only mode never goes negative.
    assert (pos.iloc[warm:] >= 0).all()


# --------------------------- vol-scaling tests ---------------------------


def test_tsmom_higher_vol_shrinks_position() -> None:
    """At fixed target_vol, a higher-vol regime must yield a *smaller*
    absolute position than a lower-vol regime — that is the entire point
    of inverse-vol sizing."""
    rng = np.random.default_rng(5)
    n = 600
    # Both series: same +80 drift over the period. Different noise scale.
    drift = np.linspace(0, 80, n)
    low_vol = 100.0 + drift + rng.normal(0, 0.5, n)
    high_vol = 100.0 + drift + rng.normal(0, 3.0, n)
    p_low = TSMomentum(lookback=252, vol_window=60).compute_position(_bars_from_close(low_vol))
    p_high = TSMomentum(lookback=252, vol_window=60).compute_position(_bars_from_close(high_vol))
    warm = 252 + 60 + 5
    assert p_low.iloc[warm:].abs().mean() > p_high.iloc[warm:].abs().mean()


def test_tsmom_position_respects_max_leverage() -> None:
    """Pathological tiny-vol input must be clipped to max_leverage."""
    # Nearly-flat price with a deterministic tiny drift → realized vol
    # very small → uncapped scale would be enormous.
    n = 600
    close = 100.0 + np.linspace(0, 0.5, n) + 0.001 * np.sin(np.arange(n) / 10.0)
    bars = _bars_from_close(close)
    strat = TSMomentum(lookback=252, vol_window=60, target_vol=0.15, max_leverage=2.0)
    pos = strat.compute_position(bars)
    assert pos.abs().max() <= 2.0 + 1e-12


# --------------------------- causality test ---------------------------


def test_tsmom_no_lookahead() -> None:
    """Truncating the input must leave the prefix of the position vector
    bit-identical. This is the strongest available test that the strategy
    does not peek at future bars."""
    rng = np.random.default_rng(6)
    n = 800
    close = 100.0 + np.cumsum(rng.normal(0, 1, n))
    bars_full = _bars_from_close(close)
    cut = 600
    bars_short = bars_full.iloc[:cut].reset_index(drop=True)

    strat = TSMomentum(lookback=252, vol_window=60)
    pos_full = strat.compute_position(bars_full)
    pos_short = strat.compute_position(bars_short)
    pd.testing.assert_series_equal(
        pos_full.iloc[:cut].reset_index(drop=True),
        pos_short.reset_index(drop=True),
        check_names=False,
    )


# --------------------------- signals interface tests ---------------------------


def test_tsmom_signals_shape_and_dtype() -> None:
    """Signal arrays must be bool, same length as input bars, with the
    short branch present only when allow_short is True."""
    rng = np.random.default_rng(7)
    n = 500
    close = 100.0 + np.cumsum(rng.normal(0, 1, n))
    bars = _bars_from_close(close)

    sig_ls = TSMomentum(lookback=100, vol_window=30, allow_short=True).signals(bars)
    assert sig_ls.long_entries.dtype == bool
    assert sig_ls.long_exits.dtype == bool
    assert sig_ls.short_entries is not None
    assert sig_ls.short_exits is not None
    assert len(sig_ls.long_entries) == n
    assert len(sig_ls.short_entries) == n

    sig_lo = TSMomentum(lookback=100, vol_window=30, allow_short=False).signals(bars)
    assert sig_lo.short_entries is None
    assert sig_lo.short_exits is None


def test_tsmom_signal_entry_count_matches_sign_flips() -> None:
    """Entry events from signals() must equal sign-flip count of compute_position()."""
    rng = np.random.default_rng(8)
    n = 600
    # Random walk → many sign flips.
    close = 100.0 + np.cumsum(rng.normal(0, 1, n))
    bars = _bars_from_close(close)
    strat = TSMomentum(lookback=100, vol_window=30, allow_short=True)
    pos = strat.compute_position(bars)
    sig = strat.signals(bars)

    # Count long entries from position vector: bar t goes from ≤0 to >0.
    is_long = pos > 0
    expected_long_entries = int((is_long & ~is_long.shift(1, fill_value=False)).sum())
    assert int(sig.long_entries.sum()) == expected_long_entries
    assert sig.short_entries is not None
    is_short = pos < 0
    expected_short_entries = int((is_short & ~is_short.shift(1, fill_value=False)).sum())
    assert int(sig.short_entries.sum()) == expected_short_entries


# --------------------------- engine integration test ---------------------------


def test_tsmom_runs_under_vbt_engine_long_only() -> None:
    """Smoke test the long-only mode through the repo's VBTEngine.

    VBTEngine consumes only long_entries / long_exits, so we use the
    long-only configuration to keep the integration faithful. The
    long/short variant has its own validation harness in
    research/tsmom_backtest.py.
    """
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(9)
    n = 600
    close = 100.0 + np.cumsum(rng.normal(0, 1, n))
    bars = _bars_from_close(close)
    strat = TSMomentum(lookback=120, vol_window=30, allow_short=False)
    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(bars, strat)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
