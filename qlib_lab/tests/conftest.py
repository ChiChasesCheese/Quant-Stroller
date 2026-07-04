"""Shared fixture: one synthetic qlib bundle per test session (no network, no real data)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from qlab.data import dump, stage_bars

SYMS = ["AAA", "BBB", "CCC", "DDD"]


def synthetic_bars(seed: int = 7, days: int = 500) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    ts = pd.bdate_range("2022-01-03", periods=days, tz="UTC")
    frames: dict[str, pd.DataFrame] = {}
    for i, sym in enumerate(SYMS):
        ret = rng.normal(0.0003, 0.01 + 0.005 * i, days)
        close = 100 * np.exp(np.cumsum(ret))
        open_ = close * (1 + rng.normal(0, 0.002, days))
        high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.003, days)))
        low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.003, days)))
        vol = rng.integers(100_000, 5_000_000, days).astype(float)
        frames[sym] = pd.DataFrame(
            {"ts": ts, "open": open_, "high": high, "low": low, "close": close, "volume": vol}
        )
    return frames


@pytest.fixture(scope="session")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("qlab")
    staging = root / "staging"
    stage_bars(synthetic_bars(), staging)
    return dump(staging, root / "bundle")
