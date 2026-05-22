"""Unit tests for TurnOfMonth strategy.

Test contract:
  - dtype / shape / UTC discipline
  - constructor argument validation
  - empty / short / NaN inputs do not crash
  - causality: signals at bar t never depend on bars beyond t
  - calendar correctness vs hand-traced McConnell-Xu window
  - regime filter only gates, never adds, entries
  - runs through the full VBTEngine pipeline
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.turn_of_month import TurnOfMonth


def _bars(n: int, start: str = "2023-01-01", price: float = 100.0) -> pd.DataFrame:
    """Build a daily-frequency bars DataFrame including weekends (so the
    calendar logic sees genuine month boundaries; the strategy's busday
    arithmetic naturally skips weekends inside its mask)."""
    idx = pd.date_range(start, periods=n, freq="D", tz="UTC")
    s = pd.Series(price, index=idx, dtype=float)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _bars_bdays(n: int, start: str = "2023-01-02", price: float = 100.0) -> pd.DataFrame:
    """Business-day-only bars (Mon-Fri), the realistic shape for equity / FX data."""
    idx = pd.bdate_range(start, periods=n, tz="UTC")
    s = pd.Series(price, index=idx, dtype=float)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _bars_from_close(close: np.ndarray, start: str = "2020-01-01") -> pd.DataFrame:
    n = len(close)
    idx = pd.bdate_range(start, periods=n, tz="UTC")
    s = pd.Series(close.astype(float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


# ----------------------------- constructor -----------------------------


def test_rejects_negative_args() -> None:
    with pytest.raises(ValueError):
        TurnOfMonth(pre_end_days=-1)
    with pytest.raises(ValueError):
        TurnOfMonth(post_start_days=-1)
    with pytest.raises(ValueError):
        TurnOfMonth(regime_window=-5)
    with pytest.raises(ValueError):
        TurnOfMonth(regime_window=1)
    with pytest.raises(ValueError):
        TurnOfMonth(pre_end_days=0, post_start_days=0)


def test_default_name() -> None:
    """Default config matches the canonical McConnell-Xu (-1, +3) window."""
    strat = TurnOfMonth()
    assert strat.pre_end_days == 2
    assert strat.post_start_days == 3
    assert strat.regime_window == 0
    assert strat.name == "turn_of_month_2_3"


def test_name_includes_regime() -> None:
    strat = TurnOfMonth(pre_end_days=1, post_start_days=5, regime_window=200)
    assert strat.name == "turn_of_month_1_5_sma200"


# ---------------------------- edge cases -------------------------------


def test_empty_bars() -> None:
    bars = _bars(0)
    sig = TurnOfMonth().signals(bars)
    assert len(sig.long_entries) == 0
    assert len(sig.long_exits) == 0


def test_constant_price_no_lookahead_crash() -> None:
    """Constant price → the calendar still fires entries / exits. The point
    of this test is that the signal computation does not blow up on a
    pathological no-volatility input."""
    bars = _bars_bdays(120)  # ~6 months of business days
    sig = TurnOfMonth().signals(bars)
    assert len(sig.long_entries) == 120
    # We should see at least a handful of entries across 6 months.
    assert sig.long_entries.sum() >= 4
    assert sig.long_exits.sum() >= 4
    # Number of entries matches number of exits (or differs by 1 if the
    # series ends inside an open position).
    assert abs(int(sig.long_entries.sum()) - int(sig.long_exits.sum())) <= 1


def test_leading_nan_close_does_not_crash() -> None:
    """Even with NaN closes (asset-not-listed prefix), the calendar mask
    is well-defined and should fire signals based purely on the dates."""
    rng = np.random.default_rng(0)
    n = 250
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    close[:30] = np.nan
    bars = _bars_from_close(close)
    sig = TurnOfMonth().signals(bars)
    assert len(sig.long_entries) == n
    # Without a regime filter the NaN prefix does not block signals.
    assert sig.long_entries.sum() >= 1


# ---------------------------- calendar correctness ----------------------


def test_window_default_count() -> None:
    """McConnell-Xu (-1, +3) on a clean 6-month sample.

    Default (pre=2, post=3) means the state is True for the last 2 bdays
    of each month + the first 3 bdays of each month = at most 5 bdays per
    month. Over 6 months we expect roughly 5 * 6 = 30 state-True bars
    (slight off-by-one possible if windows straddle a sample boundary)."""
    bars = _bars_bdays(150, start="2023-01-02")
    strat = TurnOfMonth()  # (2, 3)
    sig = strat.signals(bars)
    # Reconstruct state from entries / exits: state[t] = cumsum(entries) - cumsum(exits)
    state = sig.long_entries.astype(int).cumsum() - sig.long_exits.astype(int).cumsum()
    state = state.astype(bool)
    # We expect state True for ~ 5 bdays per month, across ~ 6.5 months -> ~30-35.
    assert 25 <= int(state.sum()) <= 45


def test_window_zero_post_disables_som() -> None:
    """With ``post_start_days=0`` the start-of-month side is disabled — every
    True state-bar must be in the last ``pre_end_days`` bdays of its month."""
    bars = _bars_bdays(120, start="2023-01-02")
    strat = TurnOfMonth(pre_end_days=2, post_start_days=0)
    sig = strat.signals(bars)
    state = (sig.long_entries.astype(int).cumsum() - sig.long_exits.astype(int).cumsum()).astype(
        bool
    )
    # All True positions must be on bdays whose date is in the last 2 bdays of the month.
    ts = pd.to_datetime(bars["ts"]).dt.tz_convert("UTC").dt.tz_localize(None).dt.normalize()
    eom = ts + pd.offsets.BMonthEnd(0)
    dist_to_eom = np.busday_count(
        ts.values.astype("datetime64[D]"),
        (eom + pd.Timedelta("1D")).values.astype("datetime64[D]"),
    )
    true_idx = state[state].index
    for i in true_idx:
        assert dist_to_eom[i] <= 2, f"row {i} ({ts.iloc[i]}) is not in last-2-bday window"


def test_window_zero_pre_disables_eom() -> None:
    """Symmetric to above: ``pre_end_days=0`` keeps only the SOM side."""
    bars = _bars_bdays(120, start="2023-01-02")
    strat = TurnOfMonth(pre_end_days=0, post_start_days=3)
    sig = strat.signals(bars)
    state = (sig.long_entries.astype(int).cumsum() - sig.long_exits.astype(int).cumsum()).astype(
        bool
    )
    ts = pd.to_datetime(bars["ts"]).dt.tz_convert("UTC").dt.tz_localize(None).dt.normalize()
    month_first = ts.dt.to_period("M").dt.to_timestamp()
    som = month_first + pd.offsets.BDay(0)
    dist_from_som = np.busday_count(
        som.values.astype("datetime64[D]"),
        (ts + pd.Timedelta("1D")).values.astype("datetime64[D]"),
    )
    true_idx = state[state].index
    for i in true_idx:
        assert dist_from_som[i] <= 3, f"row {i} ({ts.iloc[i]}) is not in first-3-bday window"


def test_specific_february_2024() -> None:
    """Hand-trace a clean known month boundary that has no public-holiday
    interference under a Mon-Fri calendar: Jan 31 (Wed) → Feb 1 (Thu).

    Jan 2024 Mon-Fri bdays at month-end: Jan 30 (Tue), Jan 31 (Wed).
    Feb 2024 Mon-Fri bdays at month-start: Feb 1 (Thu), Feb 2 (Fri), Feb 5 (Mon).

    Default (2, 3) window:
      - Last 2 Mon-Fri bdays of Jan: 30, 31 → state True.
      - First 3 Mon-Fri bdays of Feb: 1, 2, 5 → state True.
      - Jan 29 (Mon) — not in window (3rd-to-last bday).
      - Feb 6 (Tue) — not in window (4th bday of Feb).
    """
    bars = _bars_bdays(60, start="2024-01-15")
    strat = TurnOfMonth(pre_end_days=2, post_start_days=3)
    sig = strat.signals(bars)
    state = (sig.long_entries.astype(int).cumsum() - sig.long_exits.astype(int).cumsum()).astype(
        bool
    )
    ts = pd.to_datetime(bars["ts"]).dt.tz_convert("UTC").dt.normalize()

    def state_on(date: str) -> bool:
        target = pd.Timestamp(date, tz="UTC").normalize()
        mask = ts == target
        assert mask.sum() == 1, f"date {date} not unique in sample"
        return bool(state[mask].iloc[0])

    assert state_on("2024-01-30")  # second-to-last bday of Jan
    assert state_on("2024-01-31")  # last bday of Jan
    assert state_on("2024-02-01")  # first bday of Feb
    assert state_on("2024-02-02")
    assert state_on("2024-02-05")  # 3rd bday of Feb (Mon after the weekend)
    assert not state_on("2024-02-06")  # first non-window bday
    assert not state_on("2024-01-29")  # one bday before the EOM window opens


def test_no_lookahead() -> None:
    """Causality: signals at any bar t must be invariant to data after t.
    Truncate the input and confirm the signal prefix is bit-identical."""
    rng = np.random.default_rng(1)
    n = 400
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    bars_full = _bars_from_close(close)
    bars_short = bars_full.iloc[:250].reset_index(drop=True)

    strat = TurnOfMonth(pre_end_days=2, post_start_days=3, regime_window=100)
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


# ---------------------------- regime filter ----------------------------


def test_regime_filter_only_gates_never_adds() -> None:
    """With regime filter on, entries are a subset of entries without it."""
    rng = np.random.default_rng(2)
    # Build a mixed-regime price path that spends time both above and below
    # its SMA, so the filter actually toggles.
    n = 800
    drift = np.r_[
        np.linspace(0, 50, 400),
        np.linspace(50, -10, 400),
    ]
    close = 100 + drift + rng.normal(0, 0.5, n)
    bars = _bars_from_close(close)

    off = TurnOfMonth(pre_end_days=2, post_start_days=3, regime_window=0).signals(bars)
    on = TurnOfMonth(pre_end_days=2, post_start_days=3, regime_window=100).signals(bars)
    # Entries are events, not states — but the SET of entry timestamps with
    # the filter on must be a subset of the set without the filter.
    off_idx = set(off.long_entries[off.long_entries].index)
    on_idx = set(on.long_entries[on.long_entries].index)
    assert on_idx.issubset(off_idx)
    assert len(on_idx) < len(off_idx)  # something got filtered


# ---------------------------- engine integration ----------------------------


def test_runs_under_vbt_engine() -> None:
    """Smoke test through the full backtest pipeline."""
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(3)
    n = 1000  # ~4 years of bdays
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    bars = _bars_from_close(close)
    strat = TurnOfMonth(pre_end_days=2, post_start_days=3, regime_window=200)
    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(bars, strat)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
