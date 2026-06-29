"""Smoke: the [ta] extra (talib + technical) imports and computes indicators.

Skipped automatically when the extra isn't installed, so the core suite stays
green without the TA-Lib C library."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

talib = pytest.importorskip("talib.abstract")
ftt = pytest.importorskip("technical.indicators")


def _bars(n: int = 150) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    close = 100 + np.cumsum(rng.normal(0, 0.5, n))
    df = pd.DataFrame({"close": close})
    df["open"] = df["close"].shift(1).fillna(df["close"])
    df["high"] = df[["open", "close"]].max(axis=1) + 0.5
    df["low"] = df[["open", "close"]].min(axis=1) - 0.5
    df["volume"] = 1e6
    return df


def test_talib_ema_atr_finite() -> None:
    df = _bars()
    ema = np.asarray(talib.EMA(df, price="close", timeperiod=12), dtype=float)
    atr = np.asarray(talib.ATR(df), dtype=float)
    assert np.isfinite(ema[-1]) and np.isfinite(atr[-1])
    assert atr[-1] > 0


def test_technical_ichimoku_produces_cloud() -> None:
    df = _bars()
    ich = ftt.ichimoku(
        df, conversion_line_period=20, base_line_periods=60, laggin_span=120, displacement=30
    )
    for key in ("senkou_span_a", "senkou_span_b", "tenkan_sen", "kijun_sen"):
        assert key in ich
    assert pd.Series(ich["senkou_span_a"]).notna().sum() > 0
