"""Alpha101 batch: every registered alpha computes a finite, aligned, causal feature panel."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha import alpha101


def _bundle(n: int = 60, m: int = 5) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(7)
    idx = pd.date_range("2022-01-01", periods=n, freq="B", tz="UTC")
    cols = [f"S{i}" for i in range(m)]
    close = pd.DataFrame(100 * np.exp(np.cumsum(rng.normal(0, 0.02, (n, m)), axis=0)), idx, cols)
    high = close * (1 + rng.uniform(0, 0.01, (n, m)))
    low = close * (1 - rng.uniform(0, 0.01, (n, m)))
    open_ = close.shift(1).fillna(close.iloc[0])
    volume = pd.DataFrame(rng.uniform(1e5, 1e6, (n, m)), idx, cols)
    return {"open": open_, "high": high, "low": low, "close": close, "volume": volume}


def test_all_alphas_produce_aligned_finite_panels() -> None:
    b = _bundle()
    out = alpha101.compute_all(b)
    assert set(out) == set(alpha101.ALPHA101)
    for name, panel in out.items():
        assert panel.shape == b["close"].shape, name
        assert list(panel.columns) == list(b["close"].columns), name
        # each alpha yields real numbers after its warmup (not entirely NaN/inf)
        finite = np.isfinite(panel.to_numpy())
        assert finite.any(), name


@pytest.mark.parametrize("name", ["alpha003", "alpha004", "alpha101"])
def test_alpha_is_causal(name: str) -> None:
    """Truncation invariance: an alpha value at t does not change when data after t is deleted."""
    b = _bundle()
    fn = alpha101.ALPHA101[name][0]
    k = len(b["close"]) - 8
    full = fn(b)
    trunc = fn({key: v.iloc[:k] for key, v in b.items()})
    pd.testing.assert_frame_equal(
        full.iloc[:k].replace([np.inf, -np.inf], np.nan),
        trunc.replace([np.inf, -np.inf], np.nan),
        check_freq=False,
    )
