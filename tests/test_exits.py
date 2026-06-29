"""Declarative exit management (freqtrade minimal_roi / stoploss / trailing / signal)."""

from __future__ import annotations

import pandas as pd
import pytest

from quant.strategy.exits import ExitPolicy, simulate_exits


def _bars(rows: list[tuple[str, float, float, float, float]]) -> pd.DataFrame:
    idx = pd.to_datetime([r[0] for r in rows], utc=True)
    return pd.DataFrame(
        {
            "open": [r[1] for r in rows],
            "high": [r[2] for r in rows],
            "low": [r[3] for r in rows],
            "close": [r[4] for r in rows],
        },
        index=idx,
    )


def _sig(index: pd.DatetimeIndex, at: list[int]) -> pd.Series:
    s = pd.Series(False, index=index)
    if at:
        s.iloc[at] = True
    return s


# 5-minute bars; entry fills at the NEXT bar's open (freqtrade convention).
_TS = [
    "2024-06-25 13:30",
    "2024-06-25 13:35",
    "2024-06-25 13:40",
    "2024-06-25 13:45",
    "2024-06-25 13:50",
    "2024-06-25 13:55",
]


def test_stoploss_exit() -> None:
    # enter at open[t1]=100; stop at -10% = 90; t2 low 89 -> exit at 90
    bars = _bars(
        [
            (_TS[0], 100, 100, 100, 100),
            (_TS[1], 100, 101, 99, 100),  # entry fill here (open=100)
            (_TS[2], 100, 100, 89, 95),  # low 89 < 90 -> stop
            (_TS[3], 95, 96, 94, 95),
            (_TS[4], 95, 96, 94, 95),
            (_TS[5], 95, 96, 94, 95),
        ]
    )
    entries = _sig(bars.index, [0])
    policy = ExitPolicy(minimal_roi={0: 9.99}, stoploss=-0.10)
    tr = simulate_exits(entries, _sig(bars.index, []), bars, policy, bar_minutes=5)
    assert len(tr) == 1
    assert tr.iloc[0]["reason"] == "stoploss"
    assert tr.iloc[0]["entry_price"] == 100
    assert tr.iloc[0]["exit_price"] == 90
    assert tr.iloc[0]["ret"] == pytest.approx(-0.10)


def test_roi_exit() -> None:
    # enter at 100; minimal_roi {0: 0.05}; t2 high 106 >= 105 -> exit at 105
    bars = _bars(
        [
            (_TS[0], 100, 100, 100, 100),
            (_TS[1], 100, 101, 99, 100),
            (_TS[2], 100, 106, 99, 104),  # high 106 >= 105 -> roi
            (_TS[3], 104, 105, 103, 104),
            (_TS[4], 104, 105, 103, 104),
            (_TS[5], 104, 105, 103, 104),
        ]
    )
    tr = simulate_exits(
        _sig(bars.index, [0]),
        _sig(bars.index, []),
        bars,
        ExitPolicy(minimal_roi={0: 0.05}, stoploss=-1.0),
        bar_minutes=5,
    )
    assert tr.iloc[0]["reason"] == "roi"
    assert tr.iloc[0]["exit_price"] == 105
    assert round(tr.iloc[0]["ret"], 4) == 0.05


def test_roi_table_time_varying() -> None:
    # roi {0: 0.10, 10: 0.0}: first 10min need +10%; after 10min exit at any profit.
    # entry at open[t1]; +10min is t3 (5min bars). t3 high>entry -> exit at breakeven+.
    bars = _bars(
        [
            (_TS[0], 100, 100, 100, 100),
            (_TS[1], 100, 101, 99, 100),  # entry (open 100), elapsed 0
            (_TS[2], 100, 101, 99, 100),  # elapsed 5min, need +10% -> no
            (_TS[3], 100, 101, 100, 100),  # elapsed 10min, need 0% -> high 101>=100 -> exit at 100
            (_TS[4], 100, 101, 99, 100),
            (_TS[5], 100, 101, 99, 100),
        ]
    )
    tr = simulate_exits(
        _sig(bars.index, [0]),
        _sig(bars.index, []),
        bars,
        ExitPolicy(minimal_roi={0: 0.10, 10: 0.0}, stoploss=-1.0),
        bar_minutes=5,
    )
    assert tr.iloc[0]["reason"] == "roi"
    assert tr.iloc[0]["exit_price"] == 100  # roi 0 -> breakeven target


def test_exit_signal() -> None:
    # no stop/roi; exit signal at t3 -> exit at close[t3]
    bars = _bars(
        [
            (_TS[0], 100, 100, 100, 100),
            (_TS[1], 100, 101, 99, 100),
            (_TS[2], 100, 101, 99, 100),
            (_TS[3], 100, 101, 99, 102),  # exit signal here -> exit at close 102
            (_TS[4], 102, 103, 101, 102),
            (_TS[5], 102, 103, 101, 102),
        ]
    )
    tr = simulate_exits(
        _sig(bars.index, [0]),
        _sig(bars.index, [3]),
        bars,
        ExitPolicy(minimal_roi={0: 9.99}, stoploss=-1.0),
        bar_minutes=5,
    )
    assert tr.iloc[0]["reason"] == "signal"
    assert tr.iloc[0]["exit_price"] == 102


def test_stoploss_beats_roi_same_bar() -> None:
    # a bar that hits BOTH stop (low) and roi (high): stop wins (conservative)
    bars = _bars(
        [
            (_TS[0], 100, 100, 100, 100),
            (_TS[1], 100, 101, 99, 100),
            (_TS[2], 100, 106, 89, 95),  # high 106>=105 (roi) AND low 89<=90 (stop)
            (_TS[3], 95, 96, 94, 95),
            (_TS[4], 95, 96, 94, 95),
            (_TS[5], 95, 96, 94, 95),
        ]
    )
    tr = simulate_exits(
        _sig(bars.index, [0]),
        _sig(bars.index, []),
        bars,
        ExitPolicy(minimal_roi={0: 0.05}, stoploss=-0.10),
        bar_minutes=5,
    )
    assert tr.iloc[0]["reason"] == "stoploss"


def test_one_trade_at_a_time() -> None:
    # entries on t0 and t1; only one open trade (entered at open[t1]); re-entry ignored
    bars = _bars(
        [
            (_TS[0], 100, 100, 100, 100),
            (_TS[1], 100, 101, 99, 100),
            (_TS[2], 100, 101, 99, 100),
            (_TS[3], 100, 101, 99, 102),
            (_TS[4], 102, 103, 101, 102),
            (_TS[5], 102, 103, 101, 102),
        ]
    )
    tr = simulate_exits(
        _sig(bars.index, [0, 1]),
        _sig(bars.index, [3]),
        bars,
        ExitPolicy(minimal_roi={0: 9.99}, stoploss=-1.0),
        bar_minutes=5,
    )
    assert len(tr) == 1


def test_trailing_stop_exit() -> None:
    # activate trailing after +5% profit, trail 3% below the peak high.
    # entry 100; t2 peak high 110 (profit 10% >= 5% -> active), trail=110*0.97=106.7;
    # t3 low 106 <= 106.7 -> exit at 106.7.
    bars = _bars(
        [
            (_TS[0], 100, 100, 100, 100),
            (_TS[1], 100, 101, 99, 100),
            (_TS[2], 100, 110, 108, 109),  # peak 110, activates trailing
            (_TS[3], 109, 110, 106, 107),  # low 106 <= 106.7 -> trailing exit
            (_TS[4], 107, 108, 106, 107),
            (_TS[5], 107, 108, 106, 107),
        ]
    )
    policy = ExitPolicy(
        minimal_roi={0: 9.99},
        stoploss=-1.0,
        trailing_stop=True,
        trailing_stop_positive=0.03,
        trailing_stop_positive_offset=0.05,
    )
    tr = simulate_exits(_sig(bars.index, [0]), _sig(bars.index, []), bars, policy, bar_minutes=5)
    assert tr.iloc[0]["reason"] == "trailing"
    assert round(tr.iloc[0]["exit_price"], 2) == 106.70


def test_simulate_is_causal() -> None:
    bars = _bars(
        [
            (_TS[0], 100, 100, 100, 100),
            (_TS[1], 100, 101, 99, 100),
            (_TS[2], 100, 100, 89, 95),  # stop at t2
            (_TS[3], 95, 96, 94, 95),
            (_TS[4], 95, 96, 94, 95),
            (_TS[5], 95, 96, 94, 95),
        ]
    )
    policy = ExitPolicy(minimal_roi={0: 9.99}, stoploss=-0.10)
    base = simulate_exits(_sig(bars.index, [0]), _sig(bars.index, []), bars, policy, bar_minutes=5)
    b2 = bars.copy()
    b2.iloc[-1] = [999, 999, 999, 999]  # change a bar after the exit
    pert = simulate_exits(_sig(bars.index, [0]), _sig(bars.index, []), b2, policy, bar_minutes=5)
    pd.testing.assert_frame_equal(base, pert)
