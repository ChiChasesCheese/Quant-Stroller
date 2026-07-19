from __future__ import annotations

import math

import pandas as pd

from quant.data.liquidity import amihud_illiquidity, apply_liquidity_filter, liquidity_mask


def _panel(vals: dict[str, list[float]]) -> pd.DataFrame:
    idx = pd.date_range("2020-01-01", periods=len(next(iter(vals.values()))), freq="B", tz="UTC")
    return pd.DataFrame(vals, index=idx, dtype=float)


def test_amihud_skips_zero_dollar_volume_and_scales() -> None:
    """Amihud ILLIQ skips zero/NaN dollar-volume bars (no divide-by-zero) and scales by 1e6."""
    close = _panel({"a": [10.0, 11.0, 12.0]})
    volume = _panel({"a": [100.0, 0.0, 100.0]})
    # returns: nan, 0.1, ~0.0909; dvol on last bar = 12*100=1200 -> 0.0909/1200 * 1e6
    # middle bar (vol=0) dropped; first return NaN dropped
    out = amihud_illiquidity(close, volume)
    assert math.isfinite(float(out["a"]))
    expected = abs(12.0 / 11.0 - 1.0) / (12.0 * 100.0) * 1e6  # only the last finite ratio
    # mean of the one surviving day after the zero-vol skip (+ first NaN pct_change)
    assert abs(float(out["a"]) - expected) < 1e-6


def test_mask_excludes_thin_names() -> None:
    close = _panel({"liquid": [100.0] * 10, "thin": [10.0] * 10})
    volume = _panel({"liquid": [1_000_000.0] * 10, "thin": [100.0] * 10})  # $100M vs $1k ADV
    mask = liquidity_mask(close, volume, min_dollar_volume=1e6, window=3)
    assert bool(mask["liquid"].iloc[-1]) is True
    assert bool(mask["thin"].iloc[-1]) is False


def test_mask_is_causal() -> None:
    # a name that becomes liquid only on the last day is still untradeable that day
    close = _panel({"x": [100.0] * 6})
    volume = _panel({"x": [10.0, 10.0, 10.0, 10.0, 10.0, 10_000_000.0]})
    mask = liquidity_mask(close, volume, min_dollar_volume=1e6, window=2)
    assert bool(mask["x"].iloc[-1]) is False  # today's volume spike can't make today tradeable


def test_apply_filter_nans_untradeable_cells() -> None:
    close = _panel({"liquid": [100.0] * 10, "thin": [10.0] * 10})
    volume = _panel({"liquid": [1_000_000.0] * 10, "thin": [100.0] * 10})
    mask = liquidity_mask(close, volume, min_dollar_volume=1e6, window=3)
    filtered = apply_liquidity_filter(close, mask)
    assert filtered["thin"].isna().all()  # thin name fully masked out
    assert filtered["liquid"].iloc[-1] == 100.0  # liquid name kept (not NaN'd)


def test_higher_threshold_keeps_fewer_names() -> None:
    close = _panel({"a": [100.0] * 8, "b": [100.0] * 8, "c": [100.0] * 8})
    volume = _panel({"a": [1e6] * 8, "b": [1e4] * 8, "c": [1e2] * 8})
    lo = liquidity_mask(close, volume, min_dollar_volume=1e5, window=3).iloc[-1].sum()
    hi = liquidity_mask(close, volume, min_dollar_volume=1e7, window=3).iloc[-1].sum()
    assert lo > hi  # tighter dollar-volume floor admits fewer names
