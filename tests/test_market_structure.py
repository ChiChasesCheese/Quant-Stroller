"""Market-structure layer: desired weights -> achievable weights given a market's rules."""

from __future__ import annotations

import pandas as pd

from quant.core.market_structure import MarketStructure, enforce_t_plus_1_intraday


def _close(vals: list[float]) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=len(vals), freq="D", tz="UTC")
    return pd.DataFrame({"A": vals}, index=idx)


def _w(vals: list[float], index: pd.Index) -> pd.DataFrame:
    return pd.DataFrame({"A": vals}, index=index)


def test_no_short_clips_negative_weights() -> None:
    ms = MarketStructure(allow_short=False)
    close = _close([100, 101, 102])
    out = ms.enforce(_w([-0.5, 0.3, -1.0], close.index), close)
    assert out["A"].tolist() == [0.0, 0.3, 0.0]


def test_short_allowed_passes_negatives_through() -> None:
    ms = MarketStructure(allow_short=True)
    close = _close([100, 101, 102])
    out = ms.enforce(_w([-0.5, 0.3, -1.0], close.index), close)
    assert out["A"].tolist() == [-0.5, 0.3, -1.0]


def test_price_limit_carries_weight_on_limit_up_day() -> None:
    # day2 closes +12% (limit-up >10%): untradeable, so carry the prior tradeable weight.
    ms = MarketStructure(price_limit_pct=0.10)
    close = _close([100, 112, 113])  # +12% then +0.9%
    out = ms.enforce(_w([0.0, 1.0, 1.0], close.index), close)
    assert out["A"].iloc[1] == 0.0  # wanted to buy on the limit-up day -> blocked, carry 0.0
    assert out["A"].iloc[2] == 1.0  # next day is normal -> trade goes through


def test_no_price_limit_when_none() -> None:
    ms = MarketStructure(price_limit_pct=None)
    close = _close([100, 130, 113])  # huge move but no limit configured
    out = ms.enforce(_w([0.0, 1.0, 0.0], close.index), close)
    assert out["A"].tolist() == [0.0, 1.0, 0.0]


def test_from_market_cn_reads_ashare_rules() -> None:
    ms = MarketStructure.from_market("cn.stock")
    assert ms.allow_short is False
    assert ms.price_limit_pct == 0.10
    assert ms.same_day_resell is False


def test_from_market_us_is_a_noop() -> None:
    ms = MarketStructure.from_market("us.stock")
    assert ms.allow_short is True
    assert ms.price_limit_pct is None


def test_as_construct_applies_rules() -> None:
    ms = MarketStructure(allow_short=False)
    construct = ms.as_construct()
    close = _close([100, 101])
    out = construct(_w([-0.5, 0.3], close.index), {"close": close})
    assert out["A"].tolist() == [0.0, 0.3]


def test_t_plus_1_intraday_blocks_same_day_resell() -> None:
    idx = pd.to_datetime(
        ["2024-01-01 09:30", "2024-01-01 10:00", "2024-01-02 09:30", "2024-01-02 10:00"], utc=True
    )
    w = _w([1.0, 0.0, 0.0, 0.0], idx)  # buy then try to sell same day; next day sell
    out = enforce_t_plus_1_intraday(w, idx)
    # same-day resell blocked (day1 bar2 holds 1.0); next-day sell allowed (day2 -> 0.0)
    assert out["A"].tolist() == [1.0, 1.0, 0.0, 0.0]


def test_t_plus_1_intraday_noop_on_daily() -> None:
    close = _close([100, 101, 102])
    w = _w([1.0, 0.0, 1.0], close.index)  # daily: each bar its own day -> no constraint
    out = enforce_t_plus_1_intraday(w, close.index)
    assert out["A"].tolist() == [1.0, 0.0, 1.0]
