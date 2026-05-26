"""Unit tests for OUReversion (symmetric z-score / OU mean reversion).

Test contract (per CLAUDE.md):
  - constructor argument validation
  - dtype / shape / length discipline; empty and short inputs do not crash
  - NaN-heavy inputs do not crash and produce no signal in the NaN region
  - the rolling z-score matches its closed-form definition (no off-by-one)
  - causality: a signal at bar t never depends on close[t+1] (truncation
    invariance)
  - the long/short state machine fires entries/exits where the threshold
    logic predicts, and the stop / time-stop flatten as designed
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.ou_reversion import OUReversion


def _bars_from_close(close: np.ndarray) -> pd.DataFrame:
    n = len(close)
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(np.asarray(close, dtype=float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _flat_bars(n: int = 60, price: float = 100.0) -> pd.DataFrame:
    return _bars_from_close(np.full(n, price))


# ----------------------------  construction  ----------------------------


def test_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        OUReversion(z_window=1)
    with pytest.raises(ValueError):
        OUReversion(entry_z=0.0)
    with pytest.raises(ValueError):
        OUReversion(exit_z=-0.1)
    with pytest.raises(ValueError):
        OUReversion(entry_z=2.0, exit_z=2.0)  # exit must be < entry
    with pytest.raises(ValueError):
        OUReversion(entry_z=2.0, stop_z=1.5)  # stop must be > entry (or 0)
    with pytest.raises(ValueError):
        OUReversion(max_hold=-1)


def test_disabled_stop_is_allowed() -> None:
    s = OUReversion(entry_z=2.0, stop_z=0.0)  # 0 == disabled, no exception
    assert s.stop_z == 0.0


# --------------------------  shape / dtype  -----------------------------


def test_signal_shape_and_dtype() -> None:
    rng = np.random.default_rng(0)
    n = 300
    x = np.zeros(n)
    for t in range(1, n):
        x[t] = 0.9 * x[t - 1] + rng.normal()
    bars = _bars_from_close(x)
    sig = OUReversion(z_window=30, entry_z=1.5).signals(bars)
    for series in (
        sig.long_entries,
        sig.long_exits,
        sig.short_entries,
        sig.short_exits,
    ):
        assert series is not None
        assert len(series) == n
        assert series.dtype == bool


def test_empty_input_does_not_crash() -> None:
    bars = _bars_from_close(np.array([], dtype=float))
    sig = OUReversion().signals(bars)
    assert len(sig.long_entries) == 0
    assert len(sig.short_entries) == 0


def test_short_input_all_false() -> None:
    """Series shorter than the warm-up window: no z-score, no signal."""
    sig = OUReversion(z_window=60).signals(_flat_bars(5))
    assert len(sig.long_entries) == 5
    assert not sig.long_entries.any()
    assert not sig.short_entries.any()


def test_constant_series_no_signal() -> None:
    """Zero volatility -> std == 0 -> z undefined -> no trades."""
    sig = OUReversion(z_window=20, entry_z=1.5).signals(_flat_bars(120))
    assert not sig.long_entries.any()
    assert not sig.short_entries.any()


def test_leading_nan_close_no_signal_in_nan_region() -> None:
    rng = np.random.default_rng(1)
    n = 300
    close = np.cumsum(rng.normal(0, 1, n))
    close[:40] = np.nan
    bars = _bars_from_close(close)
    sig = OUReversion(z_window=30, entry_z=1.5).signals(bars)
    assert len(sig.long_entries) == n
    assert not sig.long_entries.iloc[:40].any()
    assert not sig.short_entries.iloc[:40].any()


# ----------------------  z-score against closed form  -------------------


def test_zscore_matches_closed_form() -> None:
    """z_t = (x_t - mean(x[t-w:t])) / std(x[t-w:t], ddof=0); causal."""
    rng = np.random.default_rng(2)
    x = np.cumsum(rng.normal(0, 1, 200)) + 50.0
    bars = _bars_from_close(x)
    w = 25
    z = OUReversion(z_window=w).zscore(bars)
    t = 120
    window = x[t - w : t]  # strictly prior bars, excludes x[t]
    expected = (x[t] - window.mean()) / window.std(ddof=0)
    assert z.iloc[t] == pytest.approx(expected, rel=1e-9, abs=1e-9)
    # Warm-up region is NaN (need w prior observations before the first z).
    assert bool(z.iloc[:w].isna().all())


# ----------------------  state machine behaviour  -----------------------


def test_enters_short_on_high_z_long_on_low_z() -> None:
    """A spike far above the running mean -> short; far below -> long.

    A low-amplitude sinusoid baseline keeps the warm-up z-scores bounded
    well below ``entry_z`` (so no spurious entries fire), then a single
    large deviation at bar 60 forces a clean fade.
    """
    n = 80
    t = np.arange(n)
    base = 100 + 0.5 * np.sin(t / 10 * 2 * np.pi)
    s = OUReversion(z_window=30, entry_z=2.0, exit_z=0.5, stop_z=0.0)
    hi = base.copy()
    hi[60] += 10.0
    assert s.signals(_bars_from_close(hi)).short_entries.iloc[60]
    lo = base.copy()
    lo[60] -= 10.0
    assert s.signals(_bars_from_close(lo)).long_entries.iloc[60]


def test_stop_flattens_widening_deviation() -> None:
    """A deviation that keeps widening must be cut by the stop and then
    locked out (no doubling down), not carried to the end of the sample."""
    n = 140
    t = np.arange(n)
    x = 100 + 0.5 * np.sin(t / 10 * 2 * np.pi)
    for i in range(70, n):  # super-linear (accelerating) widening
        x[i] += 0.02 * (i - 69) ** 2
    bars = _bars_from_close(x)
    s = OUReversion(z_window=30, entry_z=2.0, exit_z=0.5, stop_z=4.0)
    state = s.target_state(bars)
    z = s.zscore(bars)
    # We must have opened a short and then cut it via the stop.
    trans = [i for i in range(1, n) if state.iloc[i - 1] == -1 and state.iloc[i] == 0]
    assert trans, "expected a stop-triggered short->flat transition"
    cut = trans[0]
    assert abs(z.iloc[cut]) >= s.stop_z  # the cut happened at/over the stop band
    # After the stop, while z stays elevated, no re-entry (locked out -> flat).
    assert (state.iloc[cut:] == 0).all()


def test_max_hold_forces_exit() -> None:
    """If the deviation neither reverts nor breaches the stop, the time-stop
    must flatten the position within max_hold+1 bars."""
    rng = np.random.default_rng(5)
    # Enter short on a spike, then sit at a mild, non-reverting, non-stopping level.
    x = np.zeros(200) + rng.normal(0, 0.02, 200)
    x[100:] = 0.4  # mild persistent offset: |z| stays between exit_z and stop_z
    x[100] = 5.0  # the entry spike
    bars = _bars_from_close(x)
    s = OUReversion(z_window=40, entry_z=2.0, exit_z=0.5, stop_z=20.0, max_hold=8)
    state = s.target_state(bars)
    entries = state[(state != 0) & (state.shift(1, fill_value=0) == 0)].index
    if len(entries):
        e = int(entries[0])
        held = state.iloc[e : e + s.max_hold + 2]
        assert (held == 0).any()  # flattened within the hold horizon


def test_no_lookahead_truncation_invariance() -> None:
    rng = np.random.default_rng(6)
    n = 400
    x = np.zeros(n)
    for t in range(1, n):
        x[t] = 0.95 * x[t - 1] + rng.normal()
    bars_full = _bars_from_close(x)
    bars_short = bars_full.iloc[:300].reset_index(drop=True)
    s = OUReversion(z_window=30, entry_z=2.0, exit_z=0.5, stop_z=4.0, max_hold=15)
    full = s.signals(bars_full)
    short = s.signals(bars_short)
    for attr in ("long_entries", "long_exits", "short_entries", "short_exits"):
        a = getattr(full, attr).iloc[:300].reset_index(drop=True)
        b = getattr(short, attr).reset_index(drop=True)
        pd.testing.assert_series_equal(a, b, check_names=False)


def test_runs_under_vbt_engine() -> None:
    """Long-only VBT pipeline smoke test (engine ignores the short leg)."""
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(7)
    n = 500
    x = np.zeros(n)
    for t in range(1, n):
        x[t] = 0.9 * x[t - 1] + rng.normal()
    bars = _bars_from_close(x + 100.0)  # keep price positive for vbt
    res = VBTEngine(init_cash=100_000.0, fees_bps=2.0).run(
        bars, OUReversion(z_window=30, entry_z=1.5)
    )
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary and np.isfinite(summary[key])
