"""Unit tests for TurnOfMonth.

Test contract (per CLAUDE.md):
  - dtype / shape / UTC discipline
  - empty / NaN-heavy inputs do not crash
  - causality: signal at bar t never depends on close[t+1] or ts[t+1]
  - hand-constructed timestamps fire entries on the calendar days the
    strategy says they should
  - argument validation
  - end-to-end pass through the VBT engine
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.tom import TurnOfMonth


def _bars_from_ts_and_close(ts: pd.DatetimeIndex, close: np.ndarray) -> pd.DataFrame:
    s = pd.Series(close.astype(float))
    return pd.DataFrame(
        {"ts": ts, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _daily_bars(start: str, n: int, close: np.ndarray | None = None) -> pd.DataFrame:
    idx = pd.date_range(start, periods=n, freq="D", tz="UTC")
    if close is None:
        close = np.linspace(100.0, 100.0 + n * 0.05, n)
    return _bars_from_ts_and_close(idx, close)


# ---------------------------  Constructor tests  ---------------------------


def test_tom_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TurnOfMonth(pre_days=-1)
    with pytest.raises(ValueError):
        TurnOfMonth(post_days=-1)
    with pytest.raises(ValueError):
        TurnOfMonth(pre_days=0, post_days=0)
    with pytest.raises(ValueError):
        TurnOfMonth(trend_window=1)


def test_tom_name_reflects_config() -> None:
    s_on = TurnOfMonth(pre_days=2, post_days=4, trend_window=100)
    s_off = TurnOfMonth(pre_days=2, post_days=4, trend_window=100, use_trend_filter=False)
    assert s_on.name == "tom_pre2_post4_t100"
    assert s_off.name == "tom_pre2_post4_NOFILTER"


# ----------------------  Calendar-window logic tests  ----------------------


def test_in_window_calendar_days() -> None:
    """At default pre_days=3, post_days=3 on March 2024 (31 days), days
    {1, 2, 3, 29, 30, 31} should be in window and {4..28} should not be."""
    bars = _daily_bars("2024-03-01", 31)
    strat = TurnOfMonth(pre_days=3, post_days=3, use_trend_filter=False)
    in_window = strat._in_window(bars["ts"])
    expected_in_days = {1, 2, 3, 29, 30, 31}
    days = bars["ts"].dt.day.tolist()
    for d, flag in zip(days, in_window.tolist(), strict=False):
        assert flag == (d in expected_in_days), f"day {d}: got {flag}"


def test_in_window_handles_february_leap() -> None:
    """Feb 2024 = leap year (29 days). last 2 calendar days = {28, 29}."""
    bars = _daily_bars("2024-02-01", 29)
    strat = TurnOfMonth(pre_days=2, post_days=2, use_trend_filter=False)
    in_window = strat._in_window(bars["ts"])
    expected = {1, 2, 28, 29}
    days = bars["ts"].dt.day.tolist()
    for d, flag in zip(days, in_window.tolist(), strict=False):
        assert flag == (d in expected)


def test_in_window_handles_february_non_leap() -> None:
    """Feb 2023 = 28 days. last 3 calendar days = {26, 27, 28}."""
    bars = _daily_bars("2023-02-01", 28)
    strat = TurnOfMonth(pre_days=3, post_days=3, use_trend_filter=False)
    in_window = strat._in_window(bars["ts"])
    expected = {1, 2, 3, 26, 27, 28}
    days = bars["ts"].dt.day.tolist()
    for d, flag in zip(days, in_window.tolist(), strict=False):
        assert flag == (d in expected)


def test_in_window_only_post_leg() -> None:
    bars = _daily_bars("2024-04-01", 30)
    strat = TurnOfMonth(pre_days=0, post_days=4, use_trend_filter=False)
    in_window = strat._in_window(bars["ts"])
    days = bars["ts"].dt.day.tolist()
    for d, flag in zip(days, in_window.tolist(), strict=False):
        assert flag == (d <= 4)


def test_in_window_only_pre_leg() -> None:
    bars = _daily_bars("2024-04-01", 30)
    strat = TurnOfMonth(pre_days=5, post_days=0, use_trend_filter=False)
    in_window = strat._in_window(bars["ts"])
    days = bars["ts"].dt.day.tolist()
    for d, flag in zip(days, in_window.tolist(), strict=False):
        assert flag == (d > 25)  # last 5 days of 30-day month


# ----------------------------  Signal contract  ----------------------------


def test_tom_signals_shape_and_dtype() -> None:
    bars = _daily_bars("2024-01-01", 200)
    sig = TurnOfMonth(pre_days=2, post_days=3, use_trend_filter=False).signals(bars)
    assert len(sig.long_entries) == 200
    assert len(sig.long_exits) == 200
    assert sig.long_entries.dtype == bool
    assert sig.long_exits.dtype == bool


def test_tom_signals_no_filter_fires_each_month_boundary() -> None:
    """With trend filter off, we should see exactly one entry per month
    boundary crossed into the post-window."""
    # 12 months of daily bars, no trend filter
    bars = _daily_bars("2024-01-01", 366)  # 2024 = leap year
    sig = TurnOfMonth(pre_days=3, post_days=3, use_trend_filter=False).signals(bars)
    # The window straddles month-end. Entries fire on the transition from
    # "not in window" → "in window" — which happens once per month at the
    # start of the pre-window (day 29 / 28 / 26 depending on month). So we
    # expect ~12 entries over the year.
    n_entries = int(sig.long_entries.sum())
    n_exits = int(sig.long_exits.sum())
    assert 10 <= n_entries <= 13, f"got {n_entries} entries"
    assert 10 <= n_exits <= 13, f"got {n_exits} exits"


def test_tom_no_signal_on_short_input() -> None:
    """Series shorter than the trend window: filter-on never fires."""
    bars = _daily_bars("2024-01-01", 5)
    sig = TurnOfMonth(pre_days=2, post_days=2, trend_window=200).signals(bars)
    assert len(sig.long_entries) == 5
    assert not sig.long_entries.any()


def test_tom_handles_leading_nan_close() -> None:
    """Leading NaNs (asset-not-listed): no entries fire during the NaN block
    when the trend filter is on (the SMA is NaN there, comparison is False)."""
    rng = np.random.default_rng(0)
    n = 600
    close = 100 + np.cumsum(rng.normal(0.05, 1, n))
    close[:120] = np.nan
    bars = _daily_bars("2023-01-01", n, close)
    sig = TurnOfMonth(pre_days=3, post_days=3, trend_window=200).signals(bars)
    assert len(sig.long_entries) == n
    # The trend filter is undefined in the leading NaN block, so no entries.
    assert not sig.long_entries.iloc[:120].any()


# -------------------------  Causality / look-ahead  ------------------------


def test_tom_no_lookahead() -> None:
    """Truncation invariance: prefix of signals on a longer panel must equal
    full signals on the corresponding shorter panel."""
    rng = np.random.default_rng(1)
    n = 800
    close = 100 + np.cumsum(rng.normal(0.05, 1, n))
    bars_full = _daily_bars("2022-01-01", n, close)
    bars_short = bars_full.iloc[:500].reset_index(drop=True)

    strat = TurnOfMonth(pre_days=3, post_days=3, trend_window=100)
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


# ------------------------  Trend filter behaviour  -------------------------


def test_tom_trend_filter_off_more_signals() -> None:
    """Without the trend filter we should never fire *fewer* entries on the
    same panel — the filter only ever *gates*, never *adds*."""
    rng = np.random.default_rng(2)
    n = 1500
    # Mixed regime: uptrend then downtrend then uptrend
    close = np.r_[
        100 + np.linspace(0, 50, 500) + rng.normal(0, 1, 500),
        150 + np.linspace(0, -40, 500) + rng.normal(0, 1, 500),
        110 + np.linspace(0, 60, 500) + rng.normal(0, 1, 500),
    ]
    bars = _daily_bars("2021-01-01", n, close)
    on = TurnOfMonth(pre_days=3, post_days=3, trend_window=100, use_trend_filter=True)
    off = TurnOfMonth(pre_days=3, post_days=3, trend_window=100, use_trend_filter=False)
    n_on = int(on.signals(bars).long_entries.sum())
    n_off = int(off.signals(bars).long_entries.sum())
    assert n_off >= n_on


def test_tom_trend_filter_blocks_downtrend_entries() -> None:
    """Construct a strict downtrend; the filter should block every entry."""
    n = 400
    close = np.linspace(100.0, 60.0, n)  # monotone decline
    bars = _daily_bars("2022-01-01", n, close)
    on = TurnOfMonth(pre_days=3, post_days=3, trend_window=50, use_trend_filter=True)
    off = TurnOfMonth(pre_days=3, post_days=3, trend_window=50, use_trend_filter=False)
    assert int(on.signals(bars).long_entries.sum()) == 0
    assert int(off.signals(bars).long_entries.sum()) > 0


# --------------------------  Engine smoke test  ---------------------------


def test_tom_runs_under_vbt_engine() -> None:
    """End-to-end pass through VBTEngine on a synthetic series."""
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(3)
    n = 1500
    # Inject a tiny calendar effect: bump returns on days 1-3 and 28-31 of
    # each month. ToM should pick it up.
    bars = _daily_bars("2020-01-01", n)
    boost = (bars["ts"].dt.day <= 3) | (bars["ts"].dt.day > (bars["ts"].dt.days_in_month - 3))
    drift = np.where(boost, 0.002, 0.0) + rng.normal(0, 0.01, n)
    close = 100 * np.cumprod(1 + drift)
    bars = _bars_from_ts_and_close(bars["ts"], close)

    strat = TurnOfMonth(pre_days=3, post_days=3, trend_window=100)
    res = VBTEngine(init_cash=100_000.0, fees_bps=2.0).run(bars, strat)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
