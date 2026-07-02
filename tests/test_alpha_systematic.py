"""Systematic (Alpha158-style) feature engine: breadth of aligned, finite, causal features."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha import systematic as sy


def _bundle(n: int = 90, m: int = 5) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(3)
    idx = pd.date_range("2022-01-01", periods=n, freq="B", tz="UTC")
    cols = [f"S{i}" for i in range(m)]
    close = pd.DataFrame(100 * np.exp(np.cumsum(rng.normal(0, 0.02, (n, m)), axis=0)), idx, cols)
    high = close * (1 + rng.uniform(0, 0.01, (n, m)))
    low = close * (1 - rng.uniform(0, 0.01, (n, m)))
    open_ = close.shift(1).fillna(close.iloc[0])
    volume = pd.DataFrame(rng.uniform(1e5, 1e6, (n, m)), idx, cols)
    return {"open": open_, "high": high, "low": low, "close": close, "volume": volume}


def test_feature_count_and_alignment() -> None:
    b = _bundle()
    f = sy.systematic_features(b)
    assert len(f) == 9 + 11 * len(sy.WINDOWS)  # kline + templates x windows = breadth
    for name, panel in f.items():
        assert panel.shape == b["close"].shape, name
        assert list(panel.columns) == list(b["close"].columns), name
        assert np.isfinite(panel.to_numpy()).any(), name  # real values after warmup


@pytest.mark.parametrize("name", ["KMID", "MA20", "RSV10", "CORR20"])
def test_features_are_causal(name: str) -> None:
    b = _bundle()
    k = len(b["close"]) - 10
    full = sy.systematic_features(b)[name]
    trunc = sy.systematic_features({key: v.iloc[:k] for key, v in b.items()})[name]
    pd.testing.assert_frame_equal(
        full.iloc[:k].replace([np.inf, -np.inf], np.nan),
        trunc.replace([np.inf, -np.inf], np.nan),
        check_freq=False,
    )
