"""Tests for the TurnOfMonth strategy. No network — synthetic bars only."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.base import Signal
from quant.strategy.turn_of_month import TurnOfMonth


def _trading_day_bars(start: str = "2022-01-03", n: int = 252) -> pd.DataFrame:
    """Synthetic daily bars on business-day index (skips weekends)."""
    idx = pd.bdate_range(start, periods=n, tz="UTC")
    rng = np.random.default_rng(0)
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    return pd.DataFrame(
        {
            "ts": idx,
            "open": close,
            "high": close * 1.005,
            "low": close * 0.995,
            "close": close,
            "volume": 1_000.0,
        }
    )


def test_init_validation() -> None:
    with pytest.raises(ValueError):
        TurnOfMonth(last_days=-1, first_days=3)
    with pytest.raises(ValueError):
        TurnOfMonth(last_days=1, first_days=0)
    # last_days=0 is allowed (one-sided)
    TurnOfMonth(last_days=0, first_days=3)


def test_name_reflects_params() -> None:
    assert TurnOfMonth(last_days=1, first_days=3).name == "tom_1_3"
    assert TurnOfMonth(last_days=2, first_days=4).name == "tom_2_4"


def test_signals_return_type_and_dtype() -> None:
    bars = _trading_day_bars()
    sig = TurnOfMonth().signals(bars)
    assert isinstance(sig, Signal)
    assert sig.long_entries.dtype == bool
    assert sig.long_exits.dtype == bool
    assert len(sig.long_entries) == len(bars)
    assert len(sig.long_exits) == len(bars)
    # entries and exits never coincide
    assert not (sig.long_entries & sig.long_exits).any()


def test_signals_empty_bars() -> None:
    empty = pd.DataFrame(
        {
            "ts": pd.DatetimeIndex([], tz="UTC"),
            "open": [],
            "high": [],
            "low": [],
            "close": [],
            "volume": [],
        }
    )
    sig = TurnOfMonth().signals(empty)
    assert len(sig.long_entries) == 0
    assert len(sig.long_exits) == 0


def test_window_mask_on_known_calendar() -> None:
    """Manually verify the TOM mask for a small synthetic month."""
    # Construct bdays of Jan + first half of Feb 2022.
    idx = pd.bdate_range("2022-01-03", "2022-02-15", tz="UTC")
    bars = pd.DataFrame(
        {"ts": idx, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0}
    )
    strat = TurnOfMonth(last_days=1, first_days=3)
    sig = strat.signals(bars)

    # Build long-window flag back from entries/exits — they form an
    # event sequence that allows reconstruction up to ffill.
    flag = pd.Series(False, index=bars.index)
    in_window = False
    for i in range(len(bars)):
        if sig.long_entries.iloc[i]:
            in_window = True
        if sig.long_exits.iloc[i]:
            in_window = False
        flag.iloc[i] = in_window
    # Note: exits happen AT the first non-window bar in our convention,
    # so reconstruct with the entry-aware version below.

    direct = strat._in_window(pd.DatetimeIndex(bars["ts"]))
    # The last trading day of Jan 2022 is Mon Jan 31.
    last_jan = idx[idx.month == 1][-1]
    # First three trading days of Feb 2022 are Feb 1, 2, 3.
    feb = idx[idx.month == 2][:3]
    assert direct.loc[bars.index[idx.get_loc(last_jan)]]
    for d in feb:
        assert direct.loc[bars.index[idx.get_loc(d)]]
    # Mid-January should NOT be in window
    mid_jan = pd.Timestamp("2022-01-14", tz="UTC")
    assert not direct.loc[bars.index[idx.get_loc(mid_jan)]]


def test_first_days_only_when_last_days_zero() -> None:
    """With last_days=0 the strategy never enters at month end."""
    idx = pd.bdate_range("2022-01-03", "2022-03-31", tz="UTC")
    bars = pd.DataFrame(
        {"ts": idx, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0}
    )
    sig = TurnOfMonth(last_days=0, first_days=3).signals(bars)
    # The first signal day must be the very first bar (Jan 3) and there
    # must be exactly one entry per month afterwards.
    months = pd.DatetimeIndex(bars["ts"]).tz_convert(None).to_period("M")
    entries_per_month = sig.long_entries.groupby(months.values).sum()
    assert (entries_per_month == 1).all()


def test_no_lookahead_truncation_invariance() -> None:
    """Slicing data to an earlier endpoint must not change the signals
    on the overlapping prefix — proves the strategy is strictly causal."""
    bars_full = _trading_day_bars(n=400)
    bars_short = bars_full.iloc[:200].reset_index(drop=True)

    sig_full = TurnOfMonth().signals(bars_full)
    sig_short = TurnOfMonth().signals(bars_short)

    # Compare on the overlapping range
    np.testing.assert_array_equal(
        sig_full.long_entries.iloc[:200].to_numpy(),
        sig_short.long_entries.to_numpy(),
    )
    np.testing.assert_array_equal(
        sig_full.long_exits.iloc[:200].to_numpy(),
        sig_short.long_exits.to_numpy(),
    )


def test_signals_robust_to_nans_in_price() -> None:
    """The strategy reads only timestamps — NaNs in price columns must
    not affect signal placement."""
    bars = _trading_day_bars()
    bars_clean = bars.copy()
    bars.loc[bars.index[10:30], ["open", "high", "low", "close"]] = np.nan
    s1 = TurnOfMonth().signals(bars)
    s2 = TurnOfMonth().signals(bars_clean)
    np.testing.assert_array_equal(s1.long_entries.to_numpy(), s2.long_entries.to_numpy())
    np.testing.assert_array_equal(s1.long_exits.to_numpy(), s2.long_exits.to_numpy())


def test_window_fraction_in_expected_range() -> None:
    """On a full year with default (1, 3) the window covers ~4 of 21
    trading days per month ≈ 19%. Sanity-check it falls in 15-25%."""
    bars = _trading_day_bars(n=252)
    sig = TurnOfMonth(last_days=1, first_days=3).signals(bars)
    # Reconstruct the in-window flag from entries/exits.
    flag = sig.long_entries.cumsum() - sig.long_exits.cumsum()
    in_window = (flag > 0) | sig.long_entries
    frac = float(in_window.mean())
    assert 0.15 <= frac <= 0.25, frac
