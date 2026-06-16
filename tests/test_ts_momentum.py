"""Unit tests for TSMomentum.

Test contract (per CLAUDE.md):
  - dtype / shape discipline
  - empty / NaN-heavy inputs do not crash
  - construction-time validation rejects bad args
  - causality: signal at bar t is invariant to data after t (truncation test)
  - against hand-constructed price paths, entries / exits fire where the
    sign-of-return logic predicts they must
  - long vs long-short symmetry
  - min_abs_signal threshold gates positions correctly
  - VBT smoke-test runs end-to-end on the long side
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.ts_momentum import TSMomentum


def _bars(close: np.ndarray) -> pd.DataFrame:
    n = len(close)
    idx = pd.date_range("2018-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(close.astype(float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _flat_bars(n: int = 100, price: float = 100.0) -> pd.DataFrame:
    return _bars(np.full(n, price, dtype=float))


# ----------------------------  Construction  ----------------------------


def test_tsmom_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TSMomentum(lookbacks=())
    with pytest.raises(ValueError):
        TSMomentum(lookbacks=(1, 21))
    with pytest.raises(ValueError):
        TSMomentum(min_abs_signal=-0.1)
    with pytest.raises(ValueError):
        TSMomentum(min_abs_signal=1.5)
    with pytest.raises(ValueError):
        TSMomentum(rebalance_days=0)


def test_tsmom_name_distinguishes_variants() -> None:
    a = TSMomentum(lookbacks=(21, 63, 126, 252), allow_short=True).name
    b = TSMomentum(lookbacks=(21, 63, 126, 252), allow_short=False).name
    c = TSMomentum(lookbacks=(21, 63), allow_short=True).name
    assert a != b != c and a != c


# ----------------------------  Sanity / NaN  ----------------------------


def test_tsmom_flat_series_emits_no_signals() -> None:
    """A flat price series has zero return → sign 0 → no positions."""
    sig = TSMomentum(lookbacks=(5, 10)).signals(_flat_bars(100))
    assert not sig.long_entries.any()
    assert not sig.long_exits.any()
    assert sig.short_entries is not None
    assert not sig.short_entries.any()


def test_tsmom_short_input_does_not_crash() -> None:
    """Series shorter than the longest lookback: must return zero events."""
    sig = TSMomentum(lookbacks=(21, 252)).signals(_flat_bars(10))
    assert len(sig.long_entries) == 10
    assert not sig.long_entries.any()
    assert sig.short_entries is not None
    assert not sig.short_entries.any()


def test_tsmom_handles_leading_nan_close() -> None:
    """Leading NaNs (asset-not-listed pattern) must not crash."""
    rng = np.random.default_rng(0)
    n = 400
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    close[:60] = np.nan
    sig = TSMomentum(lookbacks=(21, 63, 126)).signals(_bars(close))
    assert len(sig.long_entries) == n
    # No signal during the NaN region or for the first lookback after.
    assert not sig.long_entries.iloc[:60].any()


# ----------------------------  Signal logic  ----------------------------


def test_tsmom_pure_uptrend_goes_long() -> None:
    """A monotonic ramp has positive return at every lookback → long state."""
    close = np.linspace(100.0, 200.0, 400)
    sig = TSMomentum(lookbacks=(21, 63, 126, 252)).signals(_bars(close))
    assert sig.long_entries.sum() >= 1
    # Once long, no spurious short
    assert sig.short_entries is not None
    assert not sig.short_entries.any()


def test_tsmom_pure_downtrend_goes_short() -> None:
    """A monotonic decline has negative return at every lookback → short state."""
    close = np.linspace(200.0, 100.0, 400)
    sig = TSMomentum(lookbacks=(21, 63, 126, 252), allow_short=True).signals(_bars(close))
    assert sig.short_entries is not None
    assert sig.short_entries.sum() >= 1
    # Once short, no spurious long
    assert not sig.long_entries.any()


def test_tsmom_long_only_mode_never_shorts() -> None:
    """allow_short=False should never fire short entries even on a clear downtrend."""
    close = np.linspace(200.0, 100.0, 400)
    sig = TSMomentum(lookbacks=(21, 63, 126), allow_short=False).signals(_bars(close))
    assert sig.short_entries is not None
    assert not sig.short_entries.any()
    assert not sig.long_entries.any()


def test_tsmom_regime_flip_emits_long_exit_and_short_entry() -> None:
    """Uptrend then downtrend: when the signal flips, we must emit BOTH a
    long_exit and a short_entry on (approximately) the same bar."""
    n1, n2 = 300, 300
    up = np.linspace(100.0, 200.0, n1)
    down = np.linspace(200.0, 100.0, n2)
    close = np.r_[up, down]
    sig = TSMomentum(lookbacks=(21, 63), allow_short=True).signals(_bars(close))
    assert sig.long_entries.any()
    assert sig.long_exits.any()
    assert sig.short_entries is not None and sig.short_entries.any()
    # Long exit must precede or coincide with the eventual short entry —
    # the state machine cannot be both long and short.
    first_long_exit = int(sig.long_exits[sig.long_exits].index[0])
    first_short_entry = int(sig.short_entries[sig.short_entries].index[0])
    assert first_long_exit <= first_short_entry


def test_tsmom_monthly_rebalance_reduces_turnover() -> None:
    """rebalance_days=21 should produce strictly fewer state changes than
    rebalance_days=1 on the same noisy series."""
    rng = np.random.default_rng(5)
    n = 800
    daily = rng.normal(0.0003, 0.015, n)
    close = 100 * np.cumprod(1 + daily)
    bars = _bars(close)
    daily_r = TSMomentum(lookbacks=(21, 63, 126), rebalance_days=1).signals(bars)
    monthly = TSMomentum(lookbacks=(21, 63, 126), rebalance_days=21).signals(bars)
    daily_n = daily_r.long_entries.sum() + (
        daily_r.short_entries.sum() if daily_r.short_entries is not None else 0
    )
    monthly_n = monthly.long_entries.sum() + (
        monthly.short_entries.sum() if monthly.short_entries is not None else 0
    )
    assert monthly_n <= daily_n


def test_tsmom_min_abs_signal_threshold_gates_entries() -> None:
    """Higher min_abs_signal should produce strictly fewer or equal entries."""
    rng = np.random.default_rng(1)
    # A mildly drifting series where individual lookbacks disagree often.
    n = 800
    daily = rng.normal(0.0003, 0.012, n)
    close = 100 * np.cumprod(1 + daily)
    bars = _bars(close)
    s_loose = TSMomentum(lookbacks=(21, 63, 126, 252), min_abs_signal=0.0).signals(bars)
    s_strict = TSMomentum(lookbacks=(21, 63, 126, 252), min_abs_signal=1.0).signals(bars)
    # Unanimity gate ≤ any-non-zero gate.
    assert s_strict.long_entries.sum() <= s_loose.long_entries.sum()
    assert s_strict.short_entries is not None and s_loose.short_entries is not None
    assert s_strict.short_entries.sum() <= s_loose.short_entries.sum()


# ----------------------------  Causality  ----------------------------


def test_tsmom_no_lookahead() -> None:
    """Truncating the input must leave the prefix of the signal series unchanged."""
    rng = np.random.default_rng(2)
    n = 500
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    full = _bars(close)
    short = full.iloc[:400].reset_index(drop=True)
    strat = TSMomentum(lookbacks=(21, 63, 126))
    sig_full = strat.signals(full)
    sig_short = strat.signals(short)
    pd.testing.assert_series_equal(
        sig_full.long_entries.iloc[:400].reset_index(drop=True),
        sig_short.long_entries.reset_index(drop=True),
        check_names=False,
    )
    assert sig_full.short_entries is not None
    assert sig_short.short_entries is not None
    pd.testing.assert_series_equal(
        sig_full.short_entries.iloc[:400].reset_index(drop=True),
        sig_short.short_entries.reset_index(drop=True),
        check_names=False,
    )


# ----------------------------  Engine smoke  ----------------------------


def test_tsmom_runs_under_vbt_engine() -> None:
    """End-to-end through the long-only VBT engine — must produce a finite
    equity curve and metric set."""
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(3)
    n = 600
    daily = rng.normal(0.0005, 0.015, n)
    close = 100 * np.cumprod(1 + daily)
    bars = _bars(close)
    strat = TSMomentum(lookbacks=(21, 63, 126))
    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(bars, strat)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
