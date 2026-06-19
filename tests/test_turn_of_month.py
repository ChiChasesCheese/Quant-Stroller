"""Unit tests for TurnOfMonth strategy.

Test contract (per CLAUDE.md):
  - dtype/shape/UTC discipline
  - empty / NaN-heavy / short inputs do not crash
  - causality: signal at bar t is invariant to PRICES at bars > t
  - calendar mask matches the literature definition exactly
  - state transitions translate to consistent entry/exit booleans
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.turn_of_month import TurnOfMonth


def _bars(idx: pd.DatetimeIndex, close: np.ndarray | None = None) -> pd.DataFrame:
    if close is None:
        close = np.linspace(100.0, 100.0 + 0.1 * len(idx), len(idx))
    s = pd.Series(close.astype(float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


# ---------------------------  arg-validation tests  -----------------------


def test_tom_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TurnOfMonth(days_before_eom=-1)
    with pytest.raises(ValueError):
        TurnOfMonth(days_after_bom=-1)
    with pytest.raises(ValueError):
        TurnOfMonth(days_before_eom=0, days_after_bom=0)
    with pytest.raises(ValueError):
        TurnOfMonth(trend_window=1)


# ---------------------------  TOM mask correctness  -----------------------


def test_tom_mask_marks_last_n_and_first_m_per_month() -> None:
    """Pure calendar mask must mark exactly the last `before` and first
    `after` trading days of each calendar month."""
    idx = pd.date_range("2024-01-01", "2024-04-30", freq="B", tz="UTC")
    mask = TurnOfMonth.tom_mask(pd.Series(idx), days_before_eom=2, days_after_bom=3)
    df = pd.DataFrame({"ts": idx, "in_window": mask})
    df["ym"] = df["ts"].dt.strftime("%Y-%m")
    # Per-month: first 3 + last 2 should be True (other days False unless
    # the month has <= 5 trading days, which Jan-Apr 2024 don't).
    for ym, grp in df.groupby("ym"):
        n = len(grp)
        assert grp.iloc[:3]["in_window"].all(), f"BOM-3 wrong in {ym}"
        assert grp.iloc[-2:]["in_window"].all(), f"EOM-2 wrong in {ym}"
        # mid-month bars must NOT be flagged.
        if n > 5:
            mid = grp.iloc[3:-2]["in_window"]
            assert not mid.any(), f"mid-month spurious flag in {ym}: {mid.tolist()}"


def test_tom_mask_zero_before() -> None:
    """days_before_eom=0 → only the BOM window is flagged."""
    idx = pd.date_range("2024-01-01", "2024-02-29", freq="B", tz="UTC")
    mask = TurnOfMonth.tom_mask(pd.Series(idx), days_before_eom=0, days_after_bom=2)
    df = pd.DataFrame({"ts": idx, "in_window": mask})
    df["ym"] = df["ts"].dt.strftime("%Y-%m")
    for _, grp in df.groupby("ym"):
        assert grp.iloc[:2]["in_window"].all()
        assert not grp.iloc[-2:]["in_window"].any()


def test_tom_mask_zero_after() -> None:
    """days_after_bom=0 → only the EOM window is flagged."""
    idx = pd.date_range("2024-01-01", "2024-02-29", freq="B", tz="UTC")
    mask = TurnOfMonth.tom_mask(pd.Series(idx), days_before_eom=1, days_after_bom=0)
    df = pd.DataFrame({"ts": idx, "in_window": mask})
    df["ym"] = df["ts"].dt.strftime("%Y-%m")
    for _, grp in df.groupby("ym"):
        assert grp.iloc[-1]["in_window"]
        assert not grp.iloc[:1]["in_window"].any()


# ---------------------------  signal generation  --------------------------


def test_tom_signals_default_window_fraction() -> None:
    """Default config (1/4 = 5 days/month) should put us long ~25 % of bars."""
    idx = pd.date_range("2020-01-01", "2024-12-31", freq="B", tz="UTC")
    bars = _bars(idx)
    strat = TurnOfMonth(use_trend_filter=False)
    sig = strat.signals(bars)
    # Total bars in TOM window = (entries - exits) crossings → integrate
    # state from events.
    state_arr = np.zeros(len(bars), dtype=int)
    cur = 0
    for i in range(len(bars)):
        if sig.long_entries.iloc[i]:
            cur = 1
        if sig.long_exits.iloc[i]:
            cur = 0
        state_arr[i] = cur
    frac_long = state_arr.mean()
    # 5 trading days / ~21 = 23.8 %. Allow a wider band for short samples
    # and edge-of-data effects.
    assert 0.18 < frac_long < 0.30, f"frac_long out of band: {frac_long:.3f}"


def test_tom_signals_short_input_does_not_crash() -> None:
    idx = pd.date_range("2024-01-01", periods=5, freq="B", tz="UTC")
    bars = _bars(idx)
    sig = TurnOfMonth().signals(bars)
    assert len(sig.long_entries) == 5
    assert len(sig.long_exits) == 5


def test_tom_signals_empty_input_does_not_crash() -> None:
    bars = pd.DataFrame(
        {
            "ts": pd.Series([], dtype="datetime64[ns, UTC]"),
            "open": pd.Series([], dtype=float),
            "high": pd.Series([], dtype=float),
            "low": pd.Series([], dtype=float),
            "close": pd.Series([], dtype=float),
            "volume": pd.Series([], dtype=float),
        }
    )
    sig = TurnOfMonth().signals(bars)
    assert len(sig.long_entries) == 0
    assert len(sig.long_exits) == 0


def test_tom_signals_handles_nan_close() -> None:
    """Leading NaNs in close (asset-not-listed pattern) must not crash the
    trend-filter path; pre-listing bars should not enter."""
    idx = pd.date_range("2024-01-01", periods=300, freq="B", tz="UTC")
    rng = np.random.default_rng(0)
    close = 100 + np.cumsum(rng.normal(0, 1, 300))
    close[:30] = np.nan
    bars = _bars(idx, close=close)
    sig = TurnOfMonth(trend_window=50, use_trend_filter=True).signals(bars)
    assert len(sig.long_entries) == 300
    # No entries should fire while close is NaN.
    assert not sig.long_entries.iloc[:30].any()


def test_tom_entries_exits_alternate() -> None:
    """Per-state machine, after an entry, the very next state-change event
    must be an exit (and vice versa)."""
    idx = pd.date_range("2020-01-01", "2024-12-31", freq="B", tz="UTC")
    bars = _bars(idx)
    sig = TurnOfMonth(use_trend_filter=False).signals(bars)
    events = []
    for i in range(len(bars)):
        if sig.long_entries.iloc[i]:
            events.append("E")
        if sig.long_exits.iloc[i]:
            events.append("X")
    # Sequence must be E X E X ... (or X E ... — possible only if we start
    # mid-window, which can't happen because tom_mask is False on day 0
    # for our 2020-01-01 start... but let's be lenient).
    s = "".join(events)
    assert "EE" not in s, "two entries in a row without an exit"
    assert "XX" not in s, "two exits in a row without an entry"


# ---------------------------  causality / lookahead  ----------------------


def test_tom_no_price_lookahead_filter_off() -> None:
    """With trend filter OFF, prices don't matter at all — perturb future
    prices and signal must be bit-identical."""
    idx = pd.date_range("2020-01-01", "2024-12-31", freq="B", tz="UTC")
    rng = np.random.default_rng(0)
    close1 = 100 + np.cumsum(rng.normal(0, 1, len(idx)))
    close2 = close1.copy()
    close2[500:] += rng.normal(0, 10, len(idx) - 500)  # very different future
    bars1 = _bars(idx, close=close1)
    bars2 = _bars(idx, close=close2)
    sig1 = TurnOfMonth(use_trend_filter=False).signals(bars1)
    sig2 = TurnOfMonth(use_trend_filter=False).signals(bars2)
    pd.testing.assert_series_equal(sig1.long_entries, sig2.long_entries, check_names=False)
    pd.testing.assert_series_equal(sig1.long_exits, sig2.long_exits, check_names=False)


def test_tom_no_price_lookahead_filter_on() -> None:
    """With trend filter ON, signals at bar t must be invariant to prices
    AFTER t. Truncate, recompute, and check the prefix matches."""
    idx = pd.date_range("2020-01-01", "2024-12-31", freq="B", tz="UTC")
    rng = np.random.default_rng(1)
    close = 100 + np.cumsum(rng.normal(0, 1, len(idx)))
    bars_full = _bars(idx, close=close)
    # Truncate at a month boundary so the TOM mask doesn't change in the prefix.
    # Find the last bar of June 2022.
    is_jun22 = (bars_full["ts"].dt.year == 2022) & (bars_full["ts"].dt.month == 6)
    cut = int(is_jun22[is_jun22].index[-1]) + 1
    bars_short = bars_full.iloc[:cut].reset_index(drop=True)

    strat = TurnOfMonth(trend_window=50)
    sig_full = strat.signals(bars_full)
    sig_short = strat.signals(bars_short)
    pd.testing.assert_series_equal(
        sig_full.long_entries.iloc[:cut].reset_index(drop=True),
        sig_short.long_entries.reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        sig_full.long_exits.iloc[:cut].reset_index(drop=True),
        sig_short.long_exits.reset_index(drop=True),
        check_names=False,
    )


def test_tom_trend_filter_gates_entries() -> None:
    """With the trend filter ON, an in-window bar below the trend SMA must
    not produce an entry. Construct a down-only price path and verify
    that no entries fire after the trend filter kicks in."""
    idx = pd.date_range("2020-01-01", "2024-12-31", freq="B", tz="UTC")
    # Monotonically decreasing → close < trend SMA after the warm-up.
    close = np.linspace(1000.0, 100.0, len(idx))
    bars = _bars(idx, close=close)
    on = TurnOfMonth(trend_window=100, use_trend_filter=True).signals(bars)
    off = TurnOfMonth(trend_window=100, use_trend_filter=False).signals(bars)
    # Filter ON should yield strictly fewer (or equal) entries on this path.
    assert on.long_entries.sum() <= off.long_entries.sum()
    # After warm-up + 1 (so SMA is defined), no entries should fire in the
    # OFF-trend regime.
    assert on.long_entries.iloc[150:].sum() == 0


def test_tom_runs_under_vbt_engine() -> None:
    """Smoke test through the full backtest pipeline."""
    from quant.backtest.vbt_engine import VBTEngine

    idx = pd.date_range("2020-01-01", "2024-12-31", freq="B", tz="UTC")
    rng = np.random.default_rng(7)
    close = 100 + np.cumsum(rng.normal(0.02, 1.0, len(idx)))
    bars = _bars(idx, close=close)
    strat = TurnOfMonth(use_trend_filter=False)
    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(bars, strat)
    assert len(res.equity) == len(bars)
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
