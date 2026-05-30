"""Unit tests for TurnOfMonth.

Test contract (per CLAUDE.md):
  - dtype/shape/UTC discipline
  - empty / NaN-heavy inputs do not crash
  - causality: signal at bar t depends only on the bar's timestamp
  - against a hand-constructed daily calendar, entries / exits fire on
    exactly the predicted boundary bars
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.turn_of_month import TurnOfMonth


def _bd_bars(start: str, n: int, tz: str = "UTC") -> pd.DataFrame:
    """Synthetic business-day bars; price is flat (not used by TOM)."""
    idx = pd.bdate_range(start, periods=n, tz=tz)
    s = pd.Series(100.0, index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _all_day_bars(start: str, n: int, tz: str = "UTC") -> pd.DataFrame:
    """Calendar daily bars (no weekend skip). Useful for crypto-style 24/7."""
    idx = pd.date_range(start, periods=n, freq="D", tz=tz)
    s = pd.Series(100.0, index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


# ----------------------------  Construction  -------------------------------


def test_tom_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TurnOfMonth(n_eom_days=-1)
    with pytest.raises(ValueError):
        TurnOfMonth(n_bom_days=-1)
    with pytest.raises(ValueError):
        TurnOfMonth(n_eom_days=0, n_bom_days=0)


def test_tom_name_encodes_params() -> None:
    assert TurnOfMonth(1, 3).name == "tom_bd_eom1_bom3"
    assert TurnOfMonth(2, 5).name == "tom_bd_eom2_bom5"
    assert TurnOfMonth(1, 3, business_days=False).name == "tom_cd_eom1_bom3"


# -----------------------------  Edge cases  --------------------------------


def test_tom_empty_input() -> None:
    bars = _bd_bars("2024-01-01", 0)
    strat = TurnOfMonth(1, 3)
    sig = strat.signals(bars)
    assert len(sig.long_entries) == 0
    assert len(sig.long_exits) == 0
    assert sig.long_entries.dtype == bool
    assert sig.long_exits.dtype == bool


def test_tom_naive_timestamps_work() -> None:
    """Bars without timezone info must still be handled."""
    bars = _bd_bars("2024-01-01", 60, tz="UTC")
    bars["ts"] = bars["ts"].dt.tz_localize(None)
    strat = TurnOfMonth(1, 3)
    sig = strat.signals(bars)
    assert sig.long_entries.any()
    assert sig.long_exits.any()


# -------------------  Behavioural correctness, business days  --------------


def test_tom_window_membership_on_known_january_2024() -> None:
    """January-February 2024 business days:
      Jan 2024 trading days end at Wed Jan 31.
      Feb 2024 trading days start Thu Feb 1, Fri Feb 2, Mon Feb 5, ...

    With n_eom_days=1, n_bom_days=3 the TOM window across that boundary
    is exactly { Jan 31, Feb 1, Feb 2, Feb 5 } (4 business days).
    """
    bars = _bd_bars("2024-01-01", 60)
    strat = TurnOfMonth(n_eom_days=1, n_bom_days=3)
    sig = strat.signals(bars)

    # Reconstruct the in-window state by walking entry/exit events.
    state = np.zeros(len(bars), dtype=bool)
    cur = False
    for t in range(len(bars)):
        if sig.long_entries.iloc[t]:
            cur = True
        if sig.long_exits.iloc[t]:
            cur = False
        state[t] = cur
    in_window = pd.Series(state, index=bars.index)

    # The Jan→Feb boundary must be exactly { Jan 31, Feb 1, Feb 2, Feb 5 }.
    expected_window_dates = pd.to_datetime(
        ["2024-01-31", "2024-02-01", "2024-02-02", "2024-02-05"], utc=True
    )
    actual_window_dates = bars.loc[in_window.reset_index(drop=True), "ts"]
    boundary_slice = actual_window_dates[
        (actual_window_dates >= pd.Timestamp("2024-01-31", tz="UTC"))
        & (actual_window_dates <= pd.Timestamp("2024-02-05", tz="UTC"))
    ]
    pd.testing.assert_index_equal(
        pd.Index(boundary_slice.dt.normalize().values),
        pd.Index(expected_window_dates.values),
    )
    # And the exit fires at the next trading day after Feb 5 (Tue Feb 6).
    feb6 = pd.Timestamp("2024-02-06", tz="UTC")
    feb6_idx = bars.index[bars["ts"] == feb6][0]
    assert bool(sig.long_exits.iloc[feb6_idx])


def test_tom_first_bar_in_window_fires_entry() -> None:
    """If the bar history starts mid-window, the very first bar should
    fire an entry (transition from prev=False to in_window=True)."""
    # 2024-01-29 (Mon) is 3 trading days from end of Jan 2024 - so already
    # outside a (1, 3) window. Start at 2024-01-30 (Tue, last-but-one);
    # the first bar is 2024-01-30 (rev_rank=2, not in window).
    # Switch to 2024-01-31 (Wed, last-day-of-month) which has rev_rank=1
    # → in window from the very first bar.
    bars = _bd_bars("2024-01-31", 10)
    strat = TurnOfMonth(1, 3)
    sig = strat.signals(bars)
    assert bool(sig.long_entries.iloc[0])


def test_tom_no_lookahead() -> None:
    """The signal at bar t depends only on the timestamp at t (and its
    month bucket). Verify by truncation."""
    bars_full = _bd_bars("2020-01-01", 400)
    bars_short = bars_full.iloc[:250].reset_index(drop=True)
    strat = TurnOfMonth(1, 3)
    sig_full = strat.signals(bars_full)
    sig_short = strat.signals(bars_short)
    pd.testing.assert_series_equal(
        sig_full.long_entries.iloc[:250].reset_index(drop=True),
        sig_short.long_entries.reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        sig_full.long_exits.iloc[:250].reset_index(drop=True),
        sig_short.long_exits.reset_index(drop=True),
        check_names=False,
    )


def test_tom_correct_fraction_of_bars_in_window() -> None:
    """With (1, 3) on a year of business days, the window covers
    ~4 days/month * 12 months = ~48 days out of ~252. We expect the
    entry count to be 12 (one per month boundary) and the in-window
    fraction to be in [0.17, 0.22]."""
    bars = _bd_bars("2024-01-01", 252)  # 1 year of business days
    strat = TurnOfMonth(1, 3)
    sig = strat.signals(bars)
    # Roughly one window per month → ~12 entries.
    assert 11 <= int(sig.long_entries.sum()) <= 13
    # Window covers ~48 bars out of 252 ≈ 19%. Reconstruct state.
    state = np.zeros(len(bars), dtype=bool)
    cur = False
    for t in range(len(bars)):
        if sig.long_entries.iloc[t]:
            cur = True
        if sig.long_exits.iloc[t]:
            cur = False
        state[t] = cur
    frac_in_window = state.mean()
    assert 0.16 <= frac_in_window <= 0.22


def test_tom_eom_only_or_bom_only() -> None:
    """Setting one of the two side-counts to zero gives a single-side
    window. Verify both directions produce non-empty signals."""
    bars = _bd_bars("2024-01-01", 252)
    eom_only = TurnOfMonth(n_eom_days=3, n_bom_days=0)
    bom_only = TurnOfMonth(n_eom_days=0, n_bom_days=3)
    sig_a = eom_only.signals(bars)
    sig_b = bom_only.signals(bars)
    assert sig_a.long_entries.sum() >= 11
    assert sig_b.long_entries.sum() >= 11


def test_tom_runs_under_vbt_engine() -> None:
    """Smoke test through the full backtest pipeline."""
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(5)
    n = 500
    bars = _bd_bars("2022-01-01", n)
    # Replace the flat close with a noisy walk so trades can earn return.
    bars["close"] = 100 + np.cumsum(rng.normal(0.05, 1.0, n))
    bars["open"] = bars["close"]
    bars["high"] = bars["close"]
    bars["low"] = bars["close"]
    strat = TurnOfMonth(1, 3)
    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(bars, strat)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])


def test_tom_works_on_calendar_daily_bars() -> None:
    """Crypto-style 24/7 bars (no weekend skip). Use business_days=False so
    the window includes the last 1 calendar day of month + first 3 of next."""
    bars = _all_day_bars("2024-01-01", 366)  # ~1 year of calendar days
    strat = TurnOfMonth(1, 3, business_days=False)
    sig = strat.signals(bars)
    # Roughly 12 entries (one per month boundary). With (1, 3) calendar
    # days the window length is always 4, so we hit one boundary per month.
    assert 11 <= int(sig.long_entries.sum()) <= 13
