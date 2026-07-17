"""Intraday session-leg decomposition for the intraday-momentum study."""

from __future__ import annotations

import pandas as pd
import pytest

from quant.alpha.intraday import session_legs


def _day(date: str, opens: list[float], closes: list[float]) -> pd.DataFrame:
    ts = pd.to_datetime(
        [
            f"{date} {h:02d}:{m:02d}"
            for h, m in [
                (14, 30),
                (14, 35),
                (14, 40),
                (14, 45),
                (14, 50),
                (14, 55),
                (15, 0),
                (15, 30),
                (16, 0),
            ]
        ],
        utc=True,
    )
    return pd.DataFrame(
        {"ts": ts, "open": opens, "high": closes, "low": opens, "close": closes, "volume": 1.0}
    )


def test_session_legs_splits_first_and_rest() -> None:
    # 9 5-min bars; open=100 at 14:30; +30min mark is the 14:55..15:00 bar; close=110.
    opens = [100, 101, 102, 103, 104, 105, 106, 108, 109]
    closes = [101, 102, 103, 104, 105, 106, 107, 109, 110]
    bars = _day("2024-06-25", opens, closes)
    legs = session_legs(bars, open_minutes=30)
    assert len(legs) == 1
    row = legs.iloc[0]
    # open_px = 100 (first open); mark is first bar at/after 14:30+30m = 15:00 -> close 107
    assert row["r_first"] == pytest.approx(107 / 100 - 1)
    assert row["r_rest"] == pytest.approx(110 / 107 - 1)


def test_session_legs_multiple_days() -> None:
    b1 = _day("2024-06-25", [100] * 9, [100, 100, 100, 100, 100, 100, 105, 105, 110])
    b2 = _day("2024-06-26", [200] * 9, [200, 200, 200, 200, 200, 200, 190, 190, 180])
    legs = session_legs(pd.concat([b1, b2], ignore_index=True), open_minutes=30)
    assert len(legs) == 2
    assert legs.iloc[0]["r_first"] > 0  # day 1 up into the mark
    assert legs.iloc[1]["r_first"] < 0  # day 2 down into the mark


def test_session_legs_r_first_independent_of_post_mark_bars() -> None:
    # r_first must not depend on bars after the mark (causality of the decision input)
    opens = [100] * 9
    closes = [100, 100, 100, 100, 100, 100, 105, 105, 110]
    base = session_legs(_day("2024-06-25", opens, closes), open_minutes=30).iloc[0]["r_first"]
    closes2 = closes.copy()
    closes2[-1] = 999  # change only the final (post-mark) bar
    pert = session_legs(_day("2024-06-25", opens, closes2), open_minutes=30).iloc[0]["r_first"]
    assert base == pert
