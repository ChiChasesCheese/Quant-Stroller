"""Tests-as-spec for cross-config CPCV-PBO (López de Prado AFML ch.12 + Bailey et al. PBO).

CSCV's ``probability_of_backtest_overfitting`` splits time into contiguous blocks and takes
even halves; ``cpcv_pbo`` runs the *identical* rank->logit estimator over Combinatorial
Purged CV splits instead, so (a) the IS/OOS boundary is purged + embargoed against
label/feature straddle, and (b) the same splits reconstruct the C(N,k)·k/N = C(N-1,k-1)
full backtest paths per config, whose Sharpe distribution comes along in the report.

Spec pinned here:
- path-count identity for (N,k) in {(6,2), (8,2), (10,3)};
- agreement in conclusion with the CSCV estimator on a shared synthetic matrix
  (all-noise sweep -> both flag overfitting; injected genuine edge -> both clear);
- purge red-team: configs whose pnl rows straddle the boundary (forward-overlapping
  labels) look better without purging; embargo severs the IS/OOS coupling.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from quant.experiment import cpcv_pbo
from quant.experiment.overfitting import probability_of_backtest_overfitting
from quant.experiment.splits import n_backtest_paths


def _matrix(cols: dict[str, np.ndarray]) -> pd.DataFrame:
    n = len(next(iter(cols.values())))
    idx = pd.date_range("2015-01-01", periods=n, freq="B", tz="UTC")
    return pd.DataFrame(cols, index=idx)


def _overlapping_label_matrix(seed: int, *, n: int, horizon: int, n_configs: int) -> pd.DataFrame:
    """Configs whose pnl at row t is an h-row FORWARD-overlapping label (mean of the next
    ``horizon`` innovations) — the exact leakage purge/embargo exist for: rows just before a
    test block share innovations with the block, so IS selection peeks at OOS."""
    rng = np.random.default_rng(seed)
    cols: dict[str, np.ndarray] = {}
    kernel = np.ones(horizon) / horizon
    for i in range(n_configs):
        u = rng.normal(0.0, 0.01, n + horizon)
        cols[f"c{i}"] = np.convolve(u, kernel, mode="valid")[:n]
    return _matrix(cols)


# ---------------------------------------------------------------------------
# 1. path-count identity: phi = C(N,k)·k/N, each path assembled from N group-pieces
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("n_groups", "k"), [(6, 2), (8, 2), (10, 3)])
def test_path_count_identity(n_groups: int, k: int) -> None:
    rng = np.random.default_rng(7)
    n = n_groups * 30
    m = _matrix({f"c{i}": rng.normal(0.0, 0.01, n) for i in range(4)})
    rep = cpcv_pbo(m, n_groups=n_groups, n_test_groups=k, embargo=0)
    expected = math.comb(n_groups, k) * k // n_groups
    assert rep["n_paths"] == expected == n_backtest_paths(n_groups, k)
    assert rep["n_splits"] == math.comb(n_groups, k)
    path_sharpe = rep["path_sharpe"]
    assert isinstance(path_sharpe, pd.DataFrame)
    # every config gets the full phi-path Sharpe distribution
    assert path_sharpe.shape == (expected, 4)
    assert np.isfinite(path_sharpe.to_numpy()).all()
    # each reconstructed path is assembled from exactly n_groups group-pieces
    path_splits = rep["path_splits"]
    assert isinstance(path_splits, list) and len(path_splits) == expected
    assert all(len(assignment) == n_groups for assignment in path_splits)
    # ...and each piece comes from a split that really tested that group
    splits = rep["splits"]
    assert isinstance(splits, list)
    for assignment in path_splits:
        for group, split_i in enumerate(assignment):
            assert group in splits[split_i].test_groups


# ---------------------------------------------------------------------------
# 2. consistency with the CSCV estimator on a shared synthetic matrix
# ---------------------------------------------------------------------------


def test_noise_sweep_flags_overfitting_like_cscv() -> None:
    # all configs pure noise: the IS-best is selected for luck, and on a fixed realization
    # its high IS mean forces a low OOS mean (the sums are complementary) -> both estimators
    # must land on the SAME conclusion: overfit (PBO well above the 0.5 coin-flip line).
    rng = np.random.default_rng(1)
    n = 2000
    m = _matrix({f"c{i}": rng.normal(0.0, 0.01, n) for i in range(10)})
    cscv = probability_of_backtest_overfitting(m, n_splits=8)
    cpcv = cpcv_pbo(m, n_groups=8, n_test_groups=4, embargo=0)
    assert isinstance(cscv["pbo"], float) and isinstance(cpcv["pbo"], float)
    assert cscv["pbo"] > 0.5 and cpcv["pbo"] > 0.5  # same sign of conclusion
    assert abs(cpcv["pbo"] - cscv["pbo"]) < 0.25  # and numerically close


def test_genuine_edge_clears_both_estimators() -> None:
    rng = np.random.default_rng(0)
    n = 2000
    cols = {"skill": rng.normal(0.0012, 0.01, n)}  # persistent edge (Sharpe ~1.9)
    cols.update({f"noise{i}": rng.normal(0.0, 0.01, n) for i in range(9)})
    m = _matrix(cols)
    cscv = probability_of_backtest_overfitting(m, n_splits=8)
    cpcv = cpcv_pbo(m, n_groups=8, n_test_groups=4, embargo=0)
    assert isinstance(cscv["pbo"], float) and isinstance(cpcv["pbo"], float)
    assert cscv["pbo"] < 0.2 and cpcv["pbo"] < 0.2  # same conclusion: the winner is real
    # and the skill config dominates the reconstructed path-Sharpe distribution
    path_sharpe = cpcv["path_sharpe"]
    assert isinstance(path_sharpe, pd.DataFrame)
    assert path_sharpe.mean().idxmax() == "skill"


# ---------------------------------------------------------------------------
# 3. purge red-team: boundary-straddling labels are caught by purge + embargo
# ---------------------------------------------------------------------------


def test_purged_estimate_severs_boundary_leakage() -> None:
    # With forward-overlapping labels, IS rows adjacent to a test block share innovations
    # with the block: the IS-best "peeks" at its own OOS score, so the unpurged estimate is
    # flattered — the IS-best's OOS rank (mean logit) is too high and the PBO too low.
    # Purging + embargo of the label horizon must sever that coupling, so the apparent skill
    # drops: mean logit falls and the PBO rises back toward its honest (overfit) level.
    # (Per-config IS<->OOS *correlation* is NOT a usable measure here: at embargo=0 train is
    # the exact complement of test, so the fixed-sum identity forces corr toward -1
    # mechanically, swamping the leakage term.)
    # Averaged over seeds (still hermetic) to keep the Monte-Carlo margin honest (~4 sigma).
    n, n_groups, horizon = 180, 6, 20
    lambda_gap, pbo_gap = [], []
    for seed in range(10):
        m = _overlapping_label_matrix(seed, n=n, horizon=horizon, n_configs=16)
        raw = cpcv_pbo(m, n_groups=n_groups, n_test_groups=2, embargo=0)
        purged = cpcv_pbo(m, n_groups=n_groups, n_test_groups=2, embargo=horizon)
        raw_lam, purged_lam = raw["lambdas"], purged["lambdas"]
        assert isinstance(raw_lam, np.ndarray) and isinstance(purged_lam, np.ndarray)
        lambda_gap.append(float(raw_lam.mean()) - float(purged_lam.mean()))
        raw_pbo, purged_pbo = raw["pbo"], purged["pbo"]
        assert isinstance(raw_pbo, float) and isinstance(purged_pbo, float)
        pbo_gap.append(purged_pbo - raw_pbo)
    # purge changes the result — and in the honest direction (less apparent skill):
    assert float(np.mean(lambda_gap)) > 0.0  # IS-best's OOS rank drops once purged
    assert float(np.mean(pbo_gap)) > 0.0  # and the PBO rises: the "skill" was leakage


# ---------------------------------------------------------------------------
# 4. report shape + degenerate inputs
# ---------------------------------------------------------------------------


def test_report_shape() -> None:
    rng = np.random.default_rng(2)
    m = _matrix({f"c{i}": rng.normal(0.0, 0.01, 300) for i in range(6)})
    rep = cpcv_pbo(m, n_groups=6, n_test_groups=2, embargo=2)
    assert set(rep) >= {
        "pbo",
        "n_splits",
        "n_paths",
        "n_configs",
        "n_groups",
        "n_test_groups",
        "embargo",
        "lambdas",
        "is_best",
        "is_sharpe",
        "oos_sharpe",
        "path_sharpe",
        "path_splits",
        "splits",
    }
    pbo = rep["pbo"]
    assert isinstance(pbo, float) and 0.0 <= pbo <= 1.0
    assert rep["n_configs"] == 6
    is_sharpe = rep["is_sharpe"]
    assert isinstance(is_sharpe, pd.DataFrame)
    assert is_sharpe.shape == (math.comb(6, 2), 6)
    is_best = rep["is_best"]
    assert isinstance(is_best, pd.Series) and len(is_best) == math.comb(6, 2)
    assert set(is_best) <= set(m.columns)


def test_degenerate_inputs_return_nan() -> None:
    idx = pd.date_range("2020-01-01", periods=100, freq="B", tz="UTC")
    one_config = pd.DataFrame({"only": np.zeros(100)}, index=idx)
    rep = cpcv_pbo(one_config, n_groups=6, n_test_groups=2, embargo=0)
    assert isinstance(rep["pbo"], float) and math.isnan(rep["pbo"])
    assert rep["n_splits"] == 0 and rep["n_configs"] == 1
    # too short for the requested group count
    rng = np.random.default_rng(3)
    tiny = _matrix({f"c{i}": rng.normal(0.0, 0.01, 8) for i in range(3)})
    rep = cpcv_pbo(tiny, n_groups=6, n_test_groups=2, embargo=0)
    assert isinstance(rep["pbo"], float) and math.isnan(rep["pbo"])
