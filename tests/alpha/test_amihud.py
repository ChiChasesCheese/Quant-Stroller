"""Tests-as-spec for the Amihud (2002) illiquidity measure — price impact per dollar traded.

ILLIQ_i = mean_t( |return_{i,t}| / dollar_volume_{i,t} ), the average absolute return per dollar
traded — high when a name's price lurches on little volume (illiquid, costly to trade), low for
a deep name. The capacity/impact companion to the Corwin-Schultz + sqrt-impact cost model and
the turnover/cost_drag tools. Scaled by 1e6 (Amihud's convention: impact per $1M).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.data.liquidity import amihud_illiquidity


def _panel(close: dict[str, list[float]], volume: dict[str, list[float]]) -> tuple:
    idx = pd.date_range("2020-01-01", periods=len(next(iter(close.values()))), freq="D")
    return pd.DataFrame(close, index=idx), pd.DataFrame(volume, index=idx)


def test_matches_the_hand_computed_value() -> None:
    c, v = _panel({"a": [10.0, 11.0]}, {"a": [100.0, 100.0]})
    # one return 0.1, dollar volume 11*100 = 1100 -> 0.1/1100 * 1e6
    out = amihud_illiquidity(c, v)
    assert abs(out["a"] - (0.1 / 1100.0) * 1e6) < 1e-6


def test_higher_volume_is_more_liquid() -> None:
    c, v = _panel(
        {"thin": [100.0, 110.0, 99.0], "deep": [100.0, 110.0, 99.0]},
        {"thin": [1e3, 1e3, 1e3], "deep": [1e7, 1e7, 1e7]},
    )
    out = amihud_illiquidity(c, v)
    assert out["deep"] < out["thin"]  # same returns, far more volume -> far more liquid


def test_bigger_moves_are_less_liquid() -> None:
    c, v = _panel(
        {"calm": [100.0, 101.0, 100.0], "wild": [100.0, 130.0, 100.0]},
        {"calm": [1e5, 1e5, 1e5], "wild": [1e5, 1e5, 1e5]},
    )
    out = amihud_illiquidity(c, v)
    assert out["wild"] > out["calm"]  # bigger price moves on the same volume -> more illiquid


def test_illiquidity_is_non_negative() -> None:
    rng = np.random.default_rng(0)
    n = 200
    idx = pd.date_range("2020-01-01", periods=n, freq="D")
    c = pd.DataFrame({"a": 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))}, index=idx)
    v = pd.DataFrame({"a": rng.uniform(1e5, 1e6, n)}, index=idx)
    assert (amihud_illiquidity(c, v).dropna() >= 0).all()


def test_zero_volume_bars_do_not_divide_by_zero() -> None:
    c, v = _panel({"a": [100.0, 110.0, 99.0]}, {"a": [1e5, 0.0, 1e5]})
    out = amihud_illiquidity(c, v)
    assert np.isfinite(out["a"])  # the zero-volume bar is skipped, not an inf/nan


def test_returns_one_value_per_name() -> None:
    c, v = _panel(
        {"a": [10.0, 11.0, 12.0], "b": [20.0, 19.0, 21.0]},
        {"a": [1e4, 1e4, 1e4], "b": [1e4, 1e4, 1e4]},
    )
    out = amihud_illiquidity(c, v)
    assert list(out.index) == ["a", "b"]
