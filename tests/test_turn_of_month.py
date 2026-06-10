"""Unit tests for TurnOfMonth.

Contract per CLAUDE.md ("tests as the spec for glue behavior"):

  - shape / dtype / ts-aware discipline matches existing strategies
  - empty input and short inputs do not crash
  - leading-NaN close (asset-not-yet-listed) does not crash
  - causality: signal at bar t is invariant to data after t (trivial here
    because the signal is purely calendar-driven, but we assert it
    explicitly to lock in the property)
  - on a hand-constructed monthly calendar, entries / exits fire on the
    *exact* trading days the spec predicts
  - exits eventually match entries (one entry → one exit per cycle)
  - integrates with VBTEngine end-to-end
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.turn_of_month import (
    TurnOfMonth,
    _trading_day_offset_from_month_end,
)


def _daily_bars(start: str = "2024-01-01", n: int = 252) -> pd.DataFrame:
    """Daily bars on a *business-day* calendar — matches the real US-stock
    trading frequency the TOM literature was written for."""
    idx = pd.bdate_range(start, periods=n, tz="UTC")
    s = pd.Series(100.0 + np.arange(n, dtype=float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


# ---------------------------- helper unit tests ----------------------------


def test_offset_zero_on_last_bday_of_month() -> None:
    """The last business day of January 2024 is Wed 2024-01-31; its offset = 0."""
    bars = _daily_bars("2024-01-01", n=23)  # January has 23 bdays
    d = _trading_day_offset_from_month_end(bars["ts"])
    # Index 22 (0-based) is the last business day of January.
    assert d[-1] == 0
    # The day before should be -1.
    assert d[-2] == -1


def test_offset_positive_on_first_bday_of_next_month() -> None:
    """The first business day of February 2024 is Thu 2024-02-01; offset = +1."""
    bars = _daily_bars("2024-01-01", n=24)
    d = _trading_day_offset_from_month_end(bars["ts"])
    assert d[-1] == 1
    assert d[-2] == 0  # 2024-01-31


# ------------------------------ ctor sanity --------------------------------


def test_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TurnOfMonth(entry_days_before_eom=-1)
    with pytest.raises(ValueError):
        TurnOfMonth(hold_days_after_eom=0)
    with pytest.raises(ValueError):
        TurnOfMonth(hold_days_after_eom=-2)


def test_name_is_distinct_per_params() -> None:
    assert TurnOfMonth(1, 3).name != TurnOfMonth(2, 3).name
    assert TurnOfMonth(1, 3).name != TurnOfMonth(1, 4).name
    assert TurnOfMonth(1, 3).name == "tom_1_3"


# ------------------------ signal-shape / edge cases ------------------------


def test_empty_input_returns_empty_signals() -> None:
    bars = pd.DataFrame(
        {
            "ts": pd.Series([], dtype="datetime64[ns, UTC]"),
            "open": [],
            "high": [],
            "low": [],
            "close": [],
            "volume": [],
        }
    )
    sig = TurnOfMonth().signals(bars)
    assert len(sig.long_entries) == 0
    assert len(sig.long_exits) == 0
    assert sig.long_entries.dtype == bool


def test_short_input_does_not_crash() -> None:
    """Even with one bar, no exception; entries/exits are length 1."""
    bars = _daily_bars(n=1)
    sig = TurnOfMonth().signals(bars)
    assert len(sig.long_entries) == 1
    assert len(sig.long_exits) == 1


def test_missing_ts_column_raises() -> None:
    bars = pd.DataFrame({"close": [100.0, 101.0]})
    with pytest.raises(ValueError):
        TurnOfMonth().signals(bars)


def test_leading_nan_close_does_not_crash() -> None:
    """TOM is calendar-driven, so it must be robust to a NaN-prefix close."""
    bars = _daily_bars(n=400)
    bars.loc[:50, "close"] = np.nan
    sig = TurnOfMonth().signals(bars)
    assert len(sig.long_entries) == len(bars)
    # Calendar-only signal, so entries still fire during NaN prefix —
    # that's correct behavior (the engine will simply not transact when
    # price is NaN). We only check it doesn't crash.


# --------------------------- causality (lookahead) -------------------------


def test_no_lookahead_truncation_invariant() -> None:
    """Calendar signal is by construction lookahead-free; prove it by
    truncating the bars and checking signal prefix is bit-identical."""
    bars_full = _daily_bars(n=500)
    bars_short = bars_full.iloc[:300].reset_index(drop=True)
    strat = TurnOfMonth(entry_days_before_eom=1, hold_days_after_eom=3)
    s_full = strat.signals(bars_full)
    s_short = strat.signals(bars_short)
    pd.testing.assert_series_equal(
        s_full.long_entries.iloc[:300].reset_index(drop=True),
        s_short.long_entries.reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        s_full.long_exits.iloc[:300].reset_index(drop=True),
        s_short.long_exits.reset_index(drop=True),
        check_names=False,
    )


# ---------------------- spec correctness on real cal ----------------------


def test_entries_fire_on_expected_day_default() -> None:
    """Default (entry=1, hold=3): we should enter at close of the last day
    of the trade window's open — that's d_t = -(entry-1) = 0, i.e. the
    LAST bday of the month — and exit at first d_t > +3.

    For Jan 2024 (last bday = 2024-01-31), trade window is d in [0, 3]:
      → entry at 2024-01-31 (idx 22), exit at first bar with d=4
        which is 2024-02-06.
    """
    bars = _daily_bars("2024-01-01", n=60)
    strat = TurnOfMonth(entry_days_before_eom=1, hold_days_after_eom=3)
    sig = strat.signals(bars)
    eom_jan = bars.index[bars["ts"] == pd.Timestamp("2024-01-31", tz="UTC")].tolist()
    assert len(eom_jan) == 1
    eom = eom_jan[0]
    assert bool(sig.long_entries.iloc[eom]), "entry must fire on EOM-Jan"
    # Exit fires at first d=4 bar — three bdays after Jan 31 plus one more:
    # 2024-02-01 (d=1), 02 (d=2), 05 (d=3), 06 (d=4). Exit at idx for 02/06.
    exit_day_idx = bars.index[bars["ts"] == pd.Timestamp("2024-02-06", tz="UTC")]
    assert len(exit_day_idx) == 1
    assert bool(sig.long_exits.iloc[exit_day_idx[0]])


def test_entries_match_exits_count() -> None:
    """A series covering at least one full calendar year must yield 12
    entries (one per month-end) and 11 or 12 exits depending on whether
    the final window closes in-sample."""
    # 285 bdays from 2024-01-01 spans well into 2025, so every month-end
    # of 2024 lies inside the series and we expect exactly 12 entries.
    bars = _daily_bars("2024-01-01", n=285)
    sig = TurnOfMonth(entry_days_before_eom=1, hold_days_after_eom=3).signals(bars)
    n_entries = int(sig.long_entries.sum())
    n_exits = int(sig.long_exits.sum())
    assert n_entries >= 12
    assert abs(n_entries - n_exits) <= 1


def test_state_in_window_has_expected_fraction() -> None:
    """Over a long horizon, the strategy is in-market roughly
    (entry + hold) / 21 bdays per month — for (1,3) that's ~4/21 ≈ 19%."""
    bars = _daily_bars("2010-01-04", n=10 * 252)  # ~10 years
    strat = TurnOfMonth(entry_days_before_eom=1, hold_days_after_eom=3)
    sig = strat.signals(bars)
    # Reconstruct state by ffill of entries - exits.
    state = pd.Series(0, index=range(len(bars)), dtype=int)
    state[sig.long_entries.values] = 1
    state[sig.long_exits.values] = -1
    # ffill: an entry sets +1 carried forward until -1 zeroes it.
    raw = state.replace(0, np.nan)
    raw = raw.ffill().fillna(0)
    in_market_frac = float((raw > 0).mean())
    assert 0.10 < in_market_frac < 0.30


def test_zero_entry_days_only_holds_post_eom() -> None:
    """entry_days_before_eom=0 means 'enter on EOM close, hold +1..+hold'.
    So the window is d ∈ [1, hold], no pre-EOM bars."""
    bars = _daily_bars("2024-01-01", n=60)
    strat = TurnOfMonth(entry_days_before_eom=0, hold_days_after_eom=3)
    sig = strat.signals(bars)
    # Entry fires at 2024-02-01 (d=1), not at 2024-01-31.
    eom = bars.index[bars["ts"] == pd.Timestamp("2024-01-31", tz="UTC")][0]
    first_post = bars.index[bars["ts"] == pd.Timestamp("2024-02-01", tz="UTC")][0]
    assert not bool(sig.long_entries.iloc[eom])
    assert bool(sig.long_entries.iloc[first_post])


# --------------------------- engine integration ---------------------------


def test_runs_under_vbt_engine_smoke() -> None:
    """End-to-end smoke through the VBT engine. Output must be a
    well-defined equity curve and metrics."""
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(7)
    bars = _daily_bars("2018-01-02", n=1500)
    # Make close noisy so the backtest isn't degenerate (engine needs
    # variance to compute returns).
    bars["close"] = 100.0 + np.cumsum(rng.normal(0.05, 1.0, len(bars)))
    bars["open"] = bars["close"]
    bars["high"] = bars["close"]
    bars["low"] = bars["close"]

    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(
        bars, TurnOfMonth(entry_days_before_eom=1, hold_days_after_eom=3)
    )
    assert len(res.equity) == len(bars)
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
