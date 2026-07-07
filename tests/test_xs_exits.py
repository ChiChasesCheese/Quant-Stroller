"""Cross-sectional exit overlay — stop-loss / take-profit / trailing on a factor book.

The research gate holds each name from rebalance to rebalance close-to-close; a real
hedge-fund book manages exits per position between rebalances. ``apply_exit_overlay``
zeroes a held name to cash from the bar an exit would trigger until the next rebalance,
so any cross-sectional signal can be run WITH exit management and compared honestly.

Behavior is the spec: synthetic OHLC constructed so each trigger is unambiguous, no
network, no mocks. Close-to-close granularity means the trigger bar's move is still
booked then the name goes flat (intrabar fills are the e2e gate's job — documented).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.xs_exits import apply_exit_overlay, exit_overlay_signal
from quant.strategy.exits import ExitPolicy


def _bundle(close: pd.DataFrame, high: pd.DataFrame, low: pd.DataFrame) -> dict[str, pd.DataFrame]:
    return {"close": close, "high": high, "low": low, "open": close}


def _days(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")


def test_stoploss_sends_name_to_cash_from_trigger_bar() -> None:
    idx = _days(6)
    # one held run for both names (rebalance only at day0). AAA craters day3, BBB flat.
    w = pd.DataFrame(0.5, index=idx, columns=["AAA", "BBB"])
    close = pd.DataFrame(
        {"AAA": [100, 99, 98, 86, 84, 83], "BBB": [100, 100, 100, 100, 100, 100]},
        index=idx,
        dtype=float,
    )
    low = close.copy()
    low["AAA"] = [100, 98, 97, 85, 83, 82]  # day3 low 85 < stop level 90
    high = close.copy()
    reb = np.array([True, False, False, False, False, False])
    adj = apply_exit_overlay(
        w, _bundle(close, high, low), ExitPolicy(stoploss=-0.10), rebalance=reb
    )
    # AAA held days 0-2, flat from the trigger bar (day3) onward
    assert list(adj["AAA"].to_numpy()) == [0.5, 0.5, 0.5, 0.0, 0.0, 0.0]
    assert list(adj["BBB"].to_numpy()) == [0.5] * 6  # untouched


def test_roi_takes_profit_from_trigger_bar() -> None:
    idx = _days(5)
    w = pd.DataFrame(0.5, index=idx, columns=["AAA"])
    close = pd.DataFrame({"AAA": [100, 108, 121, 122, 123]}, index=idx, dtype=float)
    high = close.copy()
    high["AAA"] = [100, 110, 125, 122, 123]  # day2 high 125 >= roi level 115
    low = close.copy()
    reb = np.array([True, False, False, False, False])
    adj = apply_exit_overlay(
        w, _bundle(close, high, low), ExitPolicy(minimal_roi={0: 0.15}), rebalance=reb
    )
    assert list(adj["AAA"].to_numpy()) == [0.5, 0.5, 0.0, 0.0, 0.0]


def test_no_trigger_leaves_book_unchanged() -> None:
    idx = _days(5)
    w = pd.DataFrame(0.5, index=idx, columns=["AAA", "BBB"])
    close = pd.DataFrame(
        {"AAA": [100, 101, 102, 101, 103], "BBB": [50, 50, 51, 50, 52]}, index=idx, dtype=float
    )
    reb = np.array([True, False, False, False, False])
    adj = apply_exit_overlay(
        w, _bundle(close, close.copy(), close.copy()), ExitPolicy(stoploss=-0.20), rebalance=reb
    )
    pd.testing.assert_frame_equal(adj, w)


def test_rebalance_re_enters_a_stopped_name() -> None:
    idx = _days(6)
    # rebalance at day0 and day3; AAA weight unchanged 0.5 across the re-strike
    w = pd.DataFrame(0.5, index=idx, columns=["AAA"])
    close = pd.DataFrame({"AAA": [100, 85, 84, 100, 101, 102]}, index=idx, dtype=float)
    low = close.copy()
    low["AAA"] = [100, 84, 83, 100, 100, 101]  # day1 low pierces stop (run 1)
    reb = np.array([True, False, False, True, False, False])
    adj = apply_exit_overlay(
        w, _bundle(close, close.copy(), low), ExitPolicy(stoploss=-0.10), rebalance=reb
    )
    # run1: exit day1 -> flat days1-2; run2 re-enters at day3 (clean) -> 0.5 days3-5
    assert list(adj["AAA"].to_numpy()) == [0.5, 0.0, 0.0, 0.5, 0.5, 0.5]


def test_short_leg_stops_on_adverse_up_move() -> None:
    idx = _days(4)
    w = pd.DataFrame(-0.5, index=idx, columns=["AAA"])  # short
    close = pd.DataFrame({"AAA": [100, 105, 113, 114]}, index=idx, dtype=float)
    high = close.copy()
    high["AAA"] = [100, 106, 115, 114]  # day2 high 115 -> short return <= -10%
    low = close.copy()
    reb = np.array([True, False, False, False])
    adj = apply_exit_overlay(
        w, _bundle(close, high, low), ExitPolicy(stoploss=-0.10), rebalance=reb
    )
    assert list(adj["AAA"].to_numpy()) == [-0.5, -0.5, 0.0, 0.0]


def test_trailing_stop_exits_after_giveback() -> None:
    idx = _days(5)
    w = pd.DataFrame(0.5, index=idx, columns=["AAA"])
    # rallies to +20% (peak) then gives back; trailing 5% below peak
    close = pd.DataFrame({"AAA": [100, 115, 120, 113, 112]}, index=idx, dtype=float)
    high = close.copy()
    high["AAA"] = [100, 116, 122, 118, 112]  # peak high 122 at day2
    low = close.copy()
    low["AAA"] = [100, 114, 119, 113, 111]  # day3 low 113 < 122*(1-0.05)=115.9 -> trail exit
    reb = np.array([True, False, False, False, False])
    policy = ExitPolicy(
        stoploss=-0.50,  # loose, so trailing fires first
        trailing_stop=True,
        trailing_stop_positive=0.05,
        trailing_stop_positive_offset=0.10,
    )
    adj = apply_exit_overlay(w, _bundle(close, high, low), policy, rebalance=reb)
    assert list(adj["AAA"].to_numpy()) == [0.5, 0.5, 0.5, 0.0, 0.0]


def test_exit_overlay_signal_wraps_a_signalfn_and_rebalances_monthly() -> None:
    # a base signal that holds AAA at 1.0 every day; overlay stops it out mid-month,
    # then the monthly rebalance (first business day of Feb) re-enters it.
    idx = pd.date_range("2020-01-01", periods=45, freq="B", tz="UTC")
    base_w = pd.DataFrame(1.0, index=idx, columns=["AAA"])

    def base(_b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return base_w

    close = pd.DataFrame(1.0, index=idx, columns=["AAA"], dtype=float)
    close.iloc[10, 0] = 0.8  # -20% on day 10 (January)
    low = close.copy()
    high = close.copy()
    bundle = _bundle(close, high, low)

    wrapped = exit_overlay_signal(base, ExitPolicy(stoploss=-0.10))
    adj = wrapped(bundle)
    jan = adj.index < pd.Timestamp("2020-02-01", tz="UTC")
    feb = ~jan
    assert (adj["AAA"][jan].to_numpy()[11:] == 0.0).all()  # flat after the Jan stop
    assert adj["AAA"][feb].to_numpy()[0] == 1.0  # re-entered at the Feb rebalance
