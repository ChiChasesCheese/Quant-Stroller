"""Unit tests for TurnOfMonth.

Test contract (per CLAUDE.md):
  - argument validation
  - dtype / shape / UTC discipline
  - empty / NaN-heavy inputs do not crash
  - signal correctly identifies the last n_end / first n_start trading
    days of each calendar month for both daily and trading-day calendars
  - causality: signal at bar t is invariant to bars after t whenever the
    truncation does not amputate the current month (truncating the last
    week of a month does change the EOM identification — that is a true
    calendar dependency, not lookahead leakage of price information)
  - smoke test through the full VBT engine
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.turn_of_month import TurnOfMonth


def _trading_day_bars(start: str, end: str, price: float = 100.0) -> pd.DataFrame:
    """Generate flat-priced bars on a Mon-Fri calendar (NYSE-ish, ignores holidays)."""
    idx = pd.bdate_range(start=start, end=end, tz="UTC")
    s = pd.Series(price, index=idx, dtype=float)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _calendar_bars(start: str, end: str, price: float = 100.0) -> pd.DataFrame:
    """Generate flat-priced bars on a calendar-day grid (every day, no skip)."""
    idx = pd.date_range(start=start, end=end, freq="D", tz="UTC")
    s = pd.Series(price, index=idx, dtype=float)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


# -------------------------- argument validation -------------------------


def test_tom_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TurnOfMonth(n_end=-1)
    with pytest.raises(ValueError):
        TurnOfMonth(n_start=-1)
    with pytest.raises(ValueError):
        TurnOfMonth(n_end=0, n_start=0)


def test_tom_name_encodes_params() -> None:
    assert TurnOfMonth(n_end=4, n_start=3).name == "tom_e4_s3"
    assert TurnOfMonth(n_end=0, n_start=5).name == "tom_e0_s5"


# ----------------------------- shape / dtype ----------------------------


def test_tom_signal_lengths_match_bars() -> None:
    bars = _trading_day_bars("2020-01-01", "2020-12-31")
    sig = TurnOfMonth().signals(bars)
    assert len(sig.long_entries) == len(bars)
    assert len(sig.long_exits) == len(bars)
    assert sig.long_entries.dtype == bool
    assert sig.long_exits.dtype == bool
    assert sig.short_entries is None
    assert sig.short_exits is None


def test_tom_empty_input_does_not_crash() -> None:
    bars = _trading_day_bars("2020-01-01", "2019-12-31")  # empty range
    assert len(bars) == 0
    sig = TurnOfMonth().signals(bars)
    assert len(sig.long_entries) == 0
    assert len(sig.long_exits) == 0


def test_tom_short_input_does_not_crash() -> None:
    bars = _trading_day_bars("2020-01-01", "2020-01-03")  # 3 bdays
    sig = TurnOfMonth(n_end=4, n_start=3).signals(bars)
    assert len(sig.long_entries) == len(bars)
    # All three days are within the first 3 of the month → all long.
    # Only the first day fires an entry (going from flat-prior to long).
    assert sig.long_entries.iloc[0]
    assert not sig.long_entries.iloc[1:].any()


def test_tom_handles_leading_nan_close() -> None:
    """Calendar-based: NaN close is fine, signal depends only on ts."""
    bars = _trading_day_bars("2020-01-01", "2020-06-30")
    bars.loc[:30, ["open", "high", "low", "close"]] = np.nan
    sig = TurnOfMonth().signals(bars)
    # At least some entries / exits should fire across 6 months
    assert sig.long_entries.sum() >= 5
    assert sig.long_exits.sum() >= 5


# ----------------------------- correctness ------------------------------


def test_tom_default_window_january_2020() -> None:
    """Hand-verify the (4-end, 3-start) window on Jan-Feb 2020.

    Jan 2020 trading days (Mon-Fri only, ignoring MLK day for simplicity):
      1=Wed   2=Thu   3=Fri   6=Mon   7=Tue   8=Wed   9=Thu  10=Fri
     13=Mon  14=Tue  15=Wed  16=Thu  17=Fri  20=Mon  21=Tue  22=Wed
     23=Thu  24=Fri  27=Mon  28=Tue  29=Wed  30=Thu  31=Fri (= 23 bdays)

    With n_end=4, n_start=3 we should be long on:
      - First 3:  Jan-1, Jan-2, Jan-3
      - Last 4:   Jan-28, 29, 30, 31

    Feb 2020 first 3: Feb-3, Feb-4, Feb-5 (Feb-1 is Saturday).
    """
    bars = _trading_day_bars("2020-01-01", "2020-02-29")
    sig = TurnOfMonth(n_end=4, n_start=3).signals(bars)

    # Reconstruct long-state from entry/exit booleans.
    state = pd.Series(False, index=bars.index)
    cur = False
    for i in range(len(bars)):
        if sig.long_entries.iloc[i]:
            cur = True
        if sig.long_exits.iloc[i]:
            cur = False
        state.iloc[i] = cur
        # Entry priority — re-set after the loop for the same-bar case.
        if sig.long_entries.iloc[i]:
            state.iloc[i] = True

    long_dates = pd.to_datetime(bars.loc[state, "ts"]).dt.date.astype(str).tolist()
    expected = {
        "2020-01-01",
        "2020-01-02",
        "2020-01-03",  # first 3 of Jan
        "2020-01-28",
        "2020-01-29",
        "2020-01-30",
        "2020-01-31",  # last 4 of Jan
        "2020-02-03",
        "2020-02-04",
        "2020-02-05",  # first 3 of Feb
        "2020-02-25",
        "2020-02-26",
        "2020-02-27",
        "2020-02-28",  # last 4 of Feb
    }
    assert set(long_dates) == expected


def test_tom_n_end_only() -> None:
    """n_start=0 disables the start side; long only at the EOM tail."""
    bars = _trading_day_bars("2020-01-01", "2020-03-31")
    sig = TurnOfMonth(n_end=2, n_start=0).signals(bars)
    # Reconstruct state.
    state = sig.long_entries.cumsum() - sig.long_exits.cumsum()
    state = state.astype(bool)
    long_dates = pd.to_datetime(bars.loc[state, "ts"]).dt.date.astype(str).tolist()
    expected = {
        "2020-01-30",
        "2020-01-31",
        "2020-02-27",
        "2020-02-28",
        "2020-03-30",
        "2020-03-31",
    }
    assert set(long_dates) == expected


def test_tom_n_start_only() -> None:
    """n_end=0 disables the EOM side; long only at the SOM head."""
    bars = _trading_day_bars("2020-01-01", "2020-03-31")
    sig = TurnOfMonth(n_end=0, n_start=2).signals(bars)
    state = sig.long_entries.cumsum() - sig.long_exits.cumsum()
    state = state.astype(bool)
    long_dates = pd.to_datetime(bars.loc[state, "ts"]).dt.date.astype(str).tolist()
    expected = {
        "2020-01-01",
        "2020-01-02",
        "2020-02-03",
        "2020-02-04",
        "2020-03-02",
        "2020-03-03",
    }
    assert set(long_dates) == expected


def test_tom_window_overlap_no_double_count() -> None:
    """If n_end + n_start exceeds the trading days in a month, the OR
    folds correctly to "long every day" rather than producing duplicated
    entries."""
    bars = _trading_day_bars("2020-01-01", "2020-03-31")
    sig = TurnOfMonth(n_end=15, n_start=15).signals(bars)
    # Across this 3-month window, there should be exactly 1 entry (very
    # first bar) and 0 exits (we end Mar-31, which is still long).
    assert sig.long_entries.sum() == 1
    assert sig.long_exits.sum() == 0
    assert sig.long_entries.iloc[0]


def test_tom_no_lookahead_within_full_months() -> None:
    """Causality: truncating the input *at a month boundary* must not
    change the prefix of the signal. Truncation strictly inside a month
    can change the EOM identification by design (the calendar query
    "is the next bar in a later month?" is genuinely informational); we
    test the safer claim that prefixes ending at month boundaries match.
    """
    bars_full = _trading_day_bars("2019-01-01", "2020-12-31")
    bars_short = bars_full[bars_full["ts"] < "2020-01-01"].reset_index(drop=True)

    strat = TurnOfMonth(n_end=4, n_start=3)
    sig_full = strat.signals(bars_full)
    sig_short = strat.signals(bars_short)

    n = len(bars_short)
    pd.testing.assert_series_equal(
        sig_full.long_entries.iloc[:n].reset_index(drop=True),
        sig_short.long_entries.reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        sig_full.long_exits.iloc[:n].reset_index(drop=True),
        sig_short.long_exits.reset_index(drop=True),
        check_names=False,
    )


def test_tom_calendar_day_bars() -> None:
    """If the input has every calendar day (no weekend skips, e.g. crypto),
    'last 4 trading days of January' becomes 'last 4 calendar days', i.e.
    Jan 28-31. We do not impose a holiday calendar; we count over whatever
    bars the input contains."""
    bars = _calendar_bars("2020-01-01", "2020-02-29")
    sig = TurnOfMonth(n_end=4, n_start=3).signals(bars)
    state = sig.long_entries.cumsum() - sig.long_exits.cumsum()
    state = state.astype(bool)
    long_dates = pd.to_datetime(bars.loc[state, "ts"]).dt.date.astype(str).tolist()
    expected = {
        "2020-01-01",
        "2020-01-02",
        "2020-01-03",
        "2020-01-28",
        "2020-01-29",
        "2020-01-30",
        "2020-01-31",
        "2020-02-01",
        "2020-02-02",
        "2020-02-03",
        "2020-02-26",
        "2020-02-27",
        "2020-02-28",
        "2020-02-29",
    }
    assert set(long_dates) == expected


def test_tom_runs_under_vbt_engine() -> None:
    """Smoke test through the full backtest pipeline, with non-flat prices
    so the equity curve actually moves."""
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(42)
    bars = _trading_day_bars("2018-01-01", "2020-12-31")
    n = len(bars)
    drift = 0.0005
    noise = rng.normal(0, 0.01, n)
    log_path = np.cumsum(np.r_[0.0, drift + noise[:-1]])
    price = 100 * np.exp(log_path)
    for col in ("open", "high", "low", "close"):
        bars[col] = price

    strat = TurnOfMonth(n_end=4, n_start=3)
    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(bars, strat)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])


def test_tom_pure_calendar_signal_independent_of_prices() -> None:
    """Two bars frames with identical timestamps but very different prices
    must produce identical signals (the strategy is purely calendar-based)."""
    bars1 = _trading_day_bars("2020-01-01", "2020-12-31", price=100.0)
    bars2 = bars1.copy()
    rng = np.random.default_rng(7)
    price2 = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, len(bars2))))
    for col in ("open", "high", "low", "close"):
        bars2[col] = price2

    sig1 = TurnOfMonth().signals(bars1)
    sig2 = TurnOfMonth().signals(bars2)
    pd.testing.assert_series_equal(sig1.long_entries, sig2.long_entries, check_names=False)
    pd.testing.assert_series_equal(sig1.long_exits, sig2.long_exits, check_names=False)
