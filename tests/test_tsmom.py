"""Unit tests for TSMomentum (Moskowitz-Ooi-Pedersen 2012 time-series momentum).

Contract per CLAUDE.md:
  - dtype / shape / UTC discipline
  - empty / NaN-heavy inputs do not crash
  - causality: signal at bar t is invariant to bars > t (no look-ahead)
  - hand-constructed price paths fire entries / exits where the
    sign-of-return rule predicts they must
  - symmetric long/short mechanics
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.tsmom import TSMomentum


def _flat_bars(n: int = 60, price: float = 100.0) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(price, index=idx, dtype=float)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _bars_from_close(close: np.ndarray) -> pd.DataFrame:
    n = len(close)
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(close.astype(float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


# -------------------- constructor / argument validation --------------------


def test_tsmom_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TSMomentum(lookback=1)
    with pytest.raises(ValueError):
        TSMomentum(lookback=0)
    with pytest.raises(ValueError):
        TSMomentum(deadband_bps=-1.0)


def test_tsmom_name_encodes_config() -> None:
    a = TSMomentum(lookback=252, deadband_bps=0, allow_short=True)
    b = TSMomentum(lookback=63, deadband_bps=25, allow_short=False)
    assert "252" in a.name and "db0" in a.name
    assert "63" in b.name and "db25" in b.name and "LONLY" in b.name


# -------------------- shape / dtype contracts --------------------


def test_tsmom_signal_shapes_match_input_length() -> None:
    bars = _flat_bars(100)
    sig = TSMomentum(lookback=20).signals(bars)
    assert len(sig.long_entries) == 100
    assert len(sig.long_exits) == 100
    assert sig.short_entries is not None
    assert sig.short_exits is not None
    assert len(sig.short_entries) == 100
    assert len(sig.short_exits) == 100
    # All four event series must be boolean dtype.
    assert sig.long_entries.dtype == bool
    assert sig.long_exits.dtype == bool
    assert sig.short_entries.dtype == bool
    assert sig.short_exits.dtype == bool


def test_tsmom_long_only_mode_emits_no_short_events() -> None:
    rng = np.random.default_rng(0)
    close = 100 + np.cumsum(rng.normal(0, 1, 400))
    bars = _bars_from_close(close)
    sig = TSMomentum(lookback=50, allow_short=False).signals(bars)
    assert sig.short_entries is not None and sig.short_exits is not None
    assert not sig.short_entries.any()
    assert not sig.short_exits.any()


# -------------------- robustness to degenerate inputs --------------------


def test_tsmom_constant_price_no_signal() -> None:
    """Trailing return is exactly 0 on a flat series; with default
    deadband=0 the rule treats 0 as flat (target state = 0 because the
    strict ``> 0`` / ``< 0`` comparisons both fail). No entries fire."""
    sig = TSMomentum(lookback=20, deadband_bps=0).signals(_flat_bars(100))
    assert not sig.long_entries.any()
    assert sig.short_entries is not None and not sig.short_entries.any()


def test_tsmom_short_input_does_not_crash() -> None:
    """Series shorter than the lookback: all signals must be False."""
    sig = TSMomentum(lookback=252).signals(_flat_bars(50))
    assert len(sig.long_entries) == 50
    assert not sig.long_entries.any()
    assert sig.short_entries is not None and not sig.short_entries.any()


def test_tsmom_leading_nan_close_safe() -> None:
    """Leading NaNs (asset-not-listed) must not crash and must not fire
    signals while the trailing window is still inside the NaN region."""
    rng = np.random.default_rng(1)
    n = 400
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    close[:80] = np.nan
    bars = _bars_from_close(close)
    sig = TSMomentum(lookback=60).signals(bars)
    assert len(sig.long_entries) == n
    # No events can fire while the window still contains NaN.
    assert not sig.long_entries.iloc[:80].any()
    assert sig.short_entries is not None
    assert not sig.short_entries.iloc[:80].any()


# -------------------- mathematical correctness --------------------


def test_tsmom_steady_uptrend_goes_long() -> None:
    """A persistent geometric uptrend: trailing return is strictly
    positive on every bar after warmup → state stays at +1 → exactly
    one long_entry near the start, no long_exits, no shorts."""
    n = 300
    close = 100.0 * (1.0 + 0.005) ** np.arange(n)  # 0.5% / bar trend
    bars = _bars_from_close(close)
    sig = TSMomentum(lookback=20, deadband_bps=0).signals(bars)
    assert sig.long_entries.sum() == 1
    assert not sig.long_exits.any()
    assert sig.short_entries is not None and not sig.short_entries.any()
    # The single entry must fire on the first bar where the lookback
    # window is fully populated AND ends at t-1, i.e. bar 21.
    first_entry = int(sig.long_entries[sig.long_entries].index[0])
    assert first_entry == 21


def test_tsmom_steady_downtrend_goes_short() -> None:
    """Mirror of the uptrend test: persistent downtrend → state -1."""
    n = 300
    close = 100.0 * (1.0 - 0.005) ** np.arange(n)
    bars = _bars_from_close(close)
    sig = TSMomentum(lookback=20, deadband_bps=0).signals(bars)
    assert sig.short_entries is not None
    assert sig.short_entries.sum() == 1
    assert sig.short_exits is not None and not sig.short_exits.any()
    assert not sig.long_entries.any()


def test_tsmom_long_only_skips_short_entry_on_downtrend() -> None:
    n = 300
    close = 100.0 * (1.0 - 0.005) ** np.arange(n)
    bars = _bars_from_close(close)
    sig = TSMomentum(lookback=20, allow_short=False).signals(bars)
    assert not sig.long_entries.any()
    assert sig.short_entries is not None and not sig.short_entries.any()


def test_tsmom_trend_flip_emits_long_exit_and_short_entry_same_bar() -> None:
    """A path that goes up then down: at the bar where the trailing-N
    return changes sign, we must fire long_exit and short_entry on the
    same bar."""
    n_up, n_down = 60, 60
    # Strong uptrend, then strong downtrend.
    p_up = 100.0 * (1.0 + 0.01) ** np.arange(n_up)
    p_dn = p_up[-1] * (1.0 - 0.02) ** np.arange(1, n_down + 1)
    close = np.concatenate([p_up, p_dn])
    bars = _bars_from_close(close)
    sig = TSMomentum(lookback=10, deadband_bps=0).signals(bars)
    # There must be at least one long_exit and one short_entry, and
    # at least one bar where both occur together.
    assert sig.long_exits.any()
    assert sig.short_entries is not None and sig.short_entries.any()
    same_bar = sig.long_exits & sig.short_entries
    assert same_bar.any(), "expected a flat-cross bar that both exits long and enters short"


def test_tsmom_deadband_suppresses_marginal_signal() -> None:
    """A drift just inside the deadband produces no signal; the same
    drift just outside produces a signal. This is the only knob whose
    behaviour we test directly."""
    n = 200
    drift_in = 1e-5
    drift_out = 5e-4
    close_in = 100.0 * (1.0 + drift_in) ** np.arange(n)
    close_out = 100.0 * (1.0 + drift_out) ** np.arange(n)

    strat = TSMomentum(lookback=20, deadband_bps=10)  # 10 bps = 0.10%
    sig_in = strat.signals(_bars_from_close(close_in))
    sig_out = strat.signals(_bars_from_close(close_out))

    # 20-bar trailing return on drift_in: (1+1e-5)^20 - 1 ≈ 2e-4 = 2 bps.
    # 20-bar trailing return on drift_out: (1+5e-4)^20 - 1 ≈ 1% = 100 bps.
    assert not sig_in.long_entries.any()
    assert sig_out.long_entries.any()


# -------------------- causality / no look-ahead --------------------


def test_tsmom_no_lookahead_truncation_invariance() -> None:
    """Signals at any bar t must be invariant to data after t. We assert
    this by truncating the input and confirming the prefix of signals is
    bit-identical."""
    rng = np.random.default_rng(7)
    n = 600
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    bars_full = _bars_from_close(close)
    bars_short = bars_full.iloc[:400].reset_index(drop=True)

    strat = TSMomentum(lookback=50, deadband_bps=25)
    sig_full = strat.signals(bars_full)
    sig_short = strat.signals(bars_short)

    pd.testing.assert_series_equal(
        sig_full.long_entries.iloc[:400].reset_index(drop=True),
        sig_short.long_entries.reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        sig_full.long_exits.iloc[:400].reset_index(drop=True),
        sig_short.long_exits.reset_index(drop=True),
        check_names=False,
    )
    assert sig_full.short_entries is not None and sig_short.short_entries is not None
    pd.testing.assert_series_equal(
        sig_full.short_entries.iloc[:400].reset_index(drop=True),
        sig_short.short_entries.reset_index(drop=True),
        check_names=False,
    )


def test_tsmom_signal_uses_only_lagged_window() -> None:
    """Tamper with close[t+1:] and confirm signal at t doesn't change.
    Strong form of the causality contract."""
    rng = np.random.default_rng(11)
    n = 300
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    bars = _bars_from_close(close)

    bars_perturbed = bars.copy()
    bars_perturbed.loc[200:, "close"] = 1e6  # absurd values after bar 200

    strat = TSMomentum(lookback=50)
    sig_clean = strat.signals(bars)
    sig_perturbed = strat.signals(bars_perturbed)

    pd.testing.assert_series_equal(
        sig_clean.long_entries.iloc[:200].reset_index(drop=True),
        sig_perturbed.long_entries.iloc[:200].reset_index(drop=True),
        check_names=False,
    )


# -------------------- exposed state helper --------------------


def test_target_state_matches_signal_state_machine() -> None:
    """The convenience ``target_state`` helper used by portfolio harnesses
    must agree with the position state implied by the (entries, exits)
    event booleans."""
    rng = np.random.default_rng(13)
    n = 500
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    bars = _bars_from_close(close)

    strat = TSMomentum(lookback=40, deadband_bps=5)
    state = strat.target_state(bars)
    sig = strat.signals(bars)

    # Reconstruct state by walking events.
    n = len(state)
    reconstructed = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        # Apply exits first then entries — consistent with a flat-cross
        # bar that fires (long_exit, short_entry) → ends at -1.
        if sig.long_exits.iloc[t]:
            cur = 0.0
        if sig.short_exits.iloc[t] if sig.short_exits is not None else False:
            cur = 0.0
        if sig.long_entries.iloc[t]:
            cur = 1.0
        if sig.short_entries.iloc[t] if sig.short_entries is not None else False:
            cur = -1.0
        reconstructed[t] = cur
    np.testing.assert_array_equal(state.to_numpy(), reconstructed)


# -------------------- engine-smoke --------------------


def test_tsmom_runs_under_vbt_engine_long_only_path() -> None:
    """Smoke test through the long-only VBT engine. The engine currently
    consumes only long_entries/long_exits, so we test the LONLY flavour
    here. Full long/short backtesting happens in research/."""
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(17)
    n = 500
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    bars = _bars_from_close(close)
    strat = TSMomentum(lookback=50, allow_short=False)
    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(bars, strat)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
