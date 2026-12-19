"""Unified factor library: full Alpha101+GTJA191 via ta_cn, tagged, batch-computed, causal."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("ta_cn", reason="alphas extra not installed")

from quant.alpha.library import compute_library, load_alpha101, load_alpha191


def _bundle(n: int = 80, m: int = 6) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(5)
    idx = pd.date_range("2022-01-01", periods=n, freq="B")
    cols = [f"S{i}" for i in range(m)]
    close = pd.DataFrame(100 * np.exp(np.cumsum(rng.normal(0, 0.02, (n, m)), axis=0)), idx, cols)
    return {
        "open": close.shift(1).fillna(100.0),
        "high": close * (1 + rng.uniform(0, 0.01, (n, m))),
        "low": close * (1 - rng.uniform(0, 0.01, (n, m))),
        "close": close,
        "volume": pd.DataFrame(rng.uniform(1e5, 1e6, (n, m)), idx, cols),
    }


def test_full_libraries_load_with_tags() -> None:
    a101, a191 = load_alpha101(), load_alpha191()
    assert len(a101) == 101 and len(a191) == 191  # plenty to go around: the FULL zoos
    for spec in list(a101.values()) + list(a191.values()):
        assert spec.license == "MIT"
        assert "ta_cn" in spec.source  # implementation attribution
    assert "arXiv:1601.00991" in next(iter(a101.values())).source  # paper attribution
    assert "GTJA" in next(iter(a191.values())).source


def test_compute_library_batch_and_skip_reasons() -> None:
    b = _bundle()
    feats, skipped = compute_library(load_alpha101(), b)
    # the bulk computes; industry/cap-dependent ones are skipped WITH a reason
    assert len(feats) >= 60, f"only {len(feats)} computed"
    assert all(v.shape[1] == b["close"].shape[1] for v in feats.values())
    ind_skips = [r for r in skipped.values() if "industry" in r or "cap" in r]
    assert ind_skips, "industry-neutralized specs should be skipped with a reason"
    assert len(feats) + len(skipped) == 101


def test_gtja191_computes_bulk() -> None:
    feats, skipped = compute_library(load_alpha191(), _bundle())
    assert len(feats) >= 150, f"only {len(feats)} computed ({len(skipped)} skipped)"
    assert len(feats) + len(skipped) == 191


@pytest.mark.parametrize("name", ["wq101_alpha_003", "wq101_alpha_012"])
def test_library_features_are_causal(name: str) -> None:
    b = _bundle()
    spec = load_alpha101()[name]
    k = len(b["close"]) - 10
    full, _ = compute_library([spec], b)
    trunc, _ = compute_library([spec], {key: v.iloc[:k] for key, v in b.items()})
    pd.testing.assert_frame_equal(full[name].iloc[:k], trunc[name], check_freq=False)
