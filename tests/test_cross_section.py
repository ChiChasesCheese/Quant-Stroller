"""Market-agnostic cross-sectional factors — write once, run on any UniversePanel's close."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.cross_section import (
    high_52w_score,
    illiquidity_score,
    low_vol_long,
    momentum_score,
    monthly_long_short,
    reversal_score,
)


def test_low_vol_long_holds_the_calmest_long_only() -> None:
    idx = pd.date_range("2024-01-01", periods=40, freq="D", tz="UTC")
    a = 100 * (1.001 ** np.arange(40))  # steady drift -> low vol
    b = 100 * (1 + 0.05 * ((-1.0) ** np.arange(40)))  # zig-zag -> high vol
    close = pd.DataFrame({"A": a, "B": b}, index=idx)
    w = low_vol_long(close, lookback=10, frac=0.5)
    assert (w.to_numpy() >= 0).all()  # long-only, no shorts
    assert w.iloc[-1].sum() == pytest.approx(1.0)  # fully invested
    assert w.iloc[-1]["A"] > w.iloc[-1]["B"]  # the calm name is held over the volatile one


def test_monthly_long_short_is_dollar_neutral_and_longs_the_top_score() -> None:
    idx = pd.date_range("2024-01-01", periods=70, freq="D", tz="UTC")
    score = pd.DataFrame(
        {"A": 4.0, "B": 3.0, "C": 2.0, "D": 1.0}, index=idx
    )  # A best, D worst, constant
    w = monthly_long_short(score, frac=0.25)
    row = w.iloc[-1]
    assert row.sum() == pytest.approx(0.0)  # dollar neutral
    assert row.abs().sum() == pytest.approx(1.0)  # unit gross
    assert row["A"] > 0 and row["D"] < 0  # long the top score, short the bottom


def test_reversal_score_ranks_the_biggest_loser_highest() -> None:
    idx = pd.date_range("2024-01-01", periods=30, freq="D", tz="UTC")
    up = 100 * (1.01 ** np.arange(30))  # winner
    down = 100 * (0.99 ** np.arange(30))  # loser
    close = pd.DataFrame({"WIN": up, "LOSE": down}, index=idx)
    s = reversal_score(close, lookback=5)
    assert s.iloc[-1]["LOSE"] > s.iloc[-1]["WIN"]  # loser scores higher (mean-reversion long)


def test_momentum_score_skips_the_recent_gap() -> None:
    idx = pd.date_range("2024-01-01", periods=300, freq="D", tz="UTC")
    close = pd.DataFrame({"M": 100 * (1.002 ** np.arange(300))}, index=idx)
    s = momentum_score(close, lookback=252, gap=21)
    assert np.isfinite(s.iloc[-1]["M"]) and s.iloc[-1]["M"] > 0  # steady uptrend -> positive 12-1


def test_high_52w_score_is_highest_at_a_new_high() -> None:
    idx = pd.date_range("2024-01-01", periods=300, freq="D", tz="UTC")
    rising = pd.DataFrame({"R": 100 * (1.001 ** np.arange(300))}, index=idx)  # always at its high
    s = high_52w_score(rising, lookback=252)
    assert s.iloc[-1]["R"] == pytest.approx(1.0, abs=1e-9)


def test_illiquidity_score_higher_for_thin_names() -> None:
    idx = pd.date_range("2024-01-01", periods=40, freq="D", tz="UTC")
    rng = np.random.default_rng(0)
    ret = rng.normal(0, 0.02, 40)
    close = pd.DataFrame(
        {"THIN": 100 * np.cumprod(1 + ret), "DEEP": 100 * np.cumprod(1 + ret)}, index=idx
    )
    volume = pd.DataFrame(
        {"THIN": [1e3] * 40, "DEEP": [1e9] * 40}, index=idx
    )  # same returns, DEEP trades far more
    s = illiquidity_score(close, volume, lookback=10)
    assert s.iloc[-1]["THIN"] > s.iloc[-1]["DEEP"]  # thin name is more illiquid (higher Amihud)
