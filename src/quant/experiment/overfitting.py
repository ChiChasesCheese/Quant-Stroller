"""Probability of Backtest Overfitting (PBO): CSCV and CPCV estimators.

Bailey, Borwein, Lopez de Prado & Zhu (2017), "The Probability of Backtest Overfitting"
(J. Computational Finance). Complements the Deflated Sharpe gate: DSR discounts the single
best Sharpe by how many configs were tried; PBO asks a different question of a whole SWEEP —
how often does the IN-SAMPLE-best configuration land BELOW the median OUT-OF-SAMPLE? A high
PBO means the sweep's winner is selected for in-sample luck that reverses out of sample.

CSCV (``probability_of_backtest_overfitting``): split time into S even blocks, take every way
of choosing S/2 as in-sample (the rest out-of-sample), pick the IS-best config, measure its
OOS relative rank, logit-transform, and report the fraction of splits where the IS-best is
below the OOS median (logit <= 0).

CPCV (``cpcv_pbo``): the same rank->logit estimator, but the S-block halving is replaced by
Combinatorial Purged CV splits (López de Prado, AFML ch.12, via ``quant.experiment.splits``):
each of the C(N,k) choices of k test groups scores every config in-sample on the purged +
embargoed complement and out-of-sample on the test groups. Purging makes the IS/OOS boundary
robust to labels/features that straddle it (CSCV's raw block boundaries are not), and the same
splits reconstruct the C(N,k)·k/N = C(N-1,k-1) full backtest paths, whose per-config Sharpe
distribution is reported alongside the PBO."""

from __future__ import annotations

from itertools import combinations

import numpy as np
import pandas as pd

from quant.experiment.splits import (
    CombinatorialSplit,
    combinatorial_purged_split,
    n_backtest_paths,
    reconstruct_cpcv_paths,
)


def _col_sharpe(block: pd.DataFrame) -> pd.Series:
    """Per-config Sharpe on a block; a zero-variance (inert) column scores ``-inf``.

    Scoring a flat column 0.0 would rank "hold cash" ABOVE every loss-making config, so the
    IS-argmax selects the non-strategy and PBO degenerates to the rank stability of cash
    (a sweep of pure losers reported ``pbo = 0.0``). A column that never moves has an
    undefined Sharpe, not a zero one, and must never win the in-sample selection."""
    sd = block.std(ddof=0)
    scored = block.mean() / sd.replace(0.0, np.nan)
    return scored.fillna(-np.inf)


MIN_INTERPRETABLE_CONFIGS = 8
"""Below this many configs the PBO staircase is coarser than the effect it is meant to show.

PBO is the frequency with which the IS-best lands below the OOS MEDIAN, so its entire
resolution is the rank grid ``1/(n_configs + 1)``. On a 4-cell grid every split contributes
one of 4 possible ranks and the estimate moves in 20-point steps — close enough to noise
that reporting it as a cross-validation of the CSCV number overstates the agreement."""


def _resolution_flags(n_configs: int) -> dict[str, object]:
    return {
        "pbo_rank_resolution": 1.0 / (n_configs + 1) if n_configs > 0 else float("nan"),
        "pbo_interpretable": n_configs >= MIN_INTERPRETABLE_CONFIGS,
    }


def _logit_rank(oos: pd.Series, best: object) -> float:
    """OOS relative rank of the IS-best config, logit-transformed (shared CSCV/CPCV core)."""
    rank = float(oos.rank().loc[best] / (len(oos) + 1))  # OOS relative rank of IS-best
    rank = min(max(rank, 1e-6), 1 - 1e-6)
    return float(np.log(rank / (1 - rank)))  # logit


def probability_of_backtest_overfitting(
    returns_matrix: pd.DataFrame, *, n_splits: int = 16
) -> dict[str, object]:
    """PBO for a matrix of per-config return streams (rows = time, columns = configurations).

    Returns the PBO (0 = no overfitting, ~0.5 = pure luck, ->1 = the IS winner systematically
    reverses OOS), the (evened) split count, the number of configs, and the rank-resolution
    flags (``pbo_rank_resolution`` / ``pbo_interpretable``, see
    :data:`MIN_INTERPRETABLE_CONFIGS`)."""
    m = returns_matrix.dropna(how="any")
    if m.shape[1] < 2 or len(m) < 4:
        return {
            "pbo": float("nan"),
            "n_splits": 0,
            "n_configs": int(m.shape[1]),
            **_resolution_flags(int(m.shape[1])),
        }
    s = n_splits if n_splits % 2 == 0 else n_splits + 1
    s = min(s, len(m))
    if s % 2:
        s -= 1
    blocks = [b for b in np.array_split(np.arange(len(m)), s) if len(b)]
    s = len(blocks)

    lambdas: list[float] = []
    for is_blocks in combinations(range(s), s // 2):
        is_rows = np.concatenate([blocks[i] for i in is_blocks])
        oos_rows = np.concatenate([blocks[i] for i in range(s) if i not in is_blocks])
        n_star = _col_sharpe(m.iloc[is_rows]).idxmax()  # in-sample best config
        oos = _col_sharpe(m.iloc[oos_rows])
        lambdas.append(_logit_rank(oos, n_star))
    arr = np.array(lambdas)
    return {
        "pbo": float((arr <= 0).mean()),
        "n_splits": s,
        "n_configs": int(m.shape[1]),
        **_resolution_flags(int(m.shape[1])),
    }


def _series_sharpe(x: pd.Series) -> float:
    """Sharpe of one reconstructed CPCV path; a zero-variance (inert) path scores ``-inf``.

    Same semantics as :func:`_col_sharpe`, and for the same reason one layer down (qs-bzon).
    ``path_sharpe`` is a paths x configs table someone will rank, and a flat path filled with
    ``0.0`` sorts a config that never took a risk ABOVE every loss-making one — the exact
    misreading qs-pbbj removed from the column scorer. A path that never moves has an undefined
    Sharpe, not a zero one.

    ``-inf`` rather than ``NaN`` because ``NaN`` is *skipped* by ``.mean()`` / ``.max()``: the
    inert path would silently drop out of any ranking, which is the lenient direction. Within one
    module "undefined Sharpe" gets one value.
    """
    sd = float(x.std(ddof=0))
    return float(x.mean() / sd) if sd > 0 else -float("inf")


def cpcv_pbo(
    returns_matrix: pd.DataFrame,
    *,
    n_groups: int = 6,
    n_test_groups: int = 2,
    embargo: int = 0,
) -> dict[str, object]:
    """PBO over the Combinatorial Purged CV split matrix, across a sweep's configs.

    ``returns_matrix`` follows the sweep convention (rows = time, columns = configurations —
    the same matrix ``search.sweep_and_pbo`` feeds :func:`probability_of_backtest_overfitting`).
    For each of the ``C(N,k)`` test-group combinations, every config is scored in-sample on
    the purged/embargoed complement and out-of-sample on the ``k`` test groups; the IS-best's
    OOS relative rank goes through the identical logit machinery as CSCV, and
    ``pbo = P(logit <= 0)``. The report also carries the per-split IS/OOS score frames, the
    IS-best per split, and the ``C(N-1, k-1)`` reconstructed backtest paths per config
    (``path_sharpe``: paths x configs; ``path_splits``: which split fills each of the
    ``n_groups`` group-pieces of each path)."""
    m = returns_matrix.dropna(how="any")
    n_configs = int(m.shape[1])
    degenerate: dict[str, object] = {
        "pbo": float("nan"),
        "n_splits": 0,
        "n_paths": 0,
        "n_configs": n_configs,
        "n_groups": n_groups,
        "n_test_groups": n_test_groups,
        "embargo": embargo,
        **_resolution_flags(n_configs),
    }
    if n_configs < 2 or len(m) < 2 * n_groups:
        return degenerate
    index = pd.DatetimeIndex(m.index)
    splits = combinatorial_purged_split(
        index, n_groups=n_groups, n_test_groups=n_test_groups, embargo=embargo
    )
    if any(len(s.train) == 0 for s in splits):  # embargo ate a whole training set
        return degenerate

    lambdas: list[float] = []
    best_ids: list[object] = []
    is_rows: list[pd.Series] = []
    oos_rows: list[pd.Series] = []
    for s in splits:
        is_scores = _col_sharpe(m.loc[s.train])
        oos_scores = _col_sharpe(m.loc[s.test])
        n_star = is_scores.idxmax()  # in-sample best config on the purged complement
        lambdas.append(_logit_rank(oos_scores, n_star))
        best_ids.append(n_star)
        is_rows.append(is_scores)
        oos_rows.append(oos_scores)
    arr = np.array(lambdas)

    # Reconstructed CPCV paths: phi = C(N,k)·k/N per config, each stitched from n_groups pieces.
    path_sharpe = pd.DataFrame(
        {
            col: [
                _series_sharpe(path)
                for path in reconstruct_cpcv_paths(
                    index, splits, [m[col].loc[s.test] for s in splits]
                )
            ]
            for col in m.columns
        }
    )
    path_splits = _path_split_assignment(splits, n_groups=n_groups)
    return {
        "pbo": float((arr <= 0).mean()),
        "n_splits": len(splits),
        "n_paths": n_backtest_paths(n_groups, n_test_groups),
        "n_configs": n_configs,
        "n_groups": n_groups,
        "n_test_groups": n_test_groups,
        "embargo": embargo,
        "lambdas": arr,
        "is_best": pd.Series(best_ids),
        "is_sharpe": pd.DataFrame(is_rows).reset_index(drop=True),
        "oos_sharpe": pd.DataFrame(oos_rows).reset_index(drop=True),
        "path_sharpe": path_sharpe,
        "path_splits": path_splits,
        "splits": splits,
        **_resolution_flags(n_configs),
    }


def _path_split_assignment(
    splits: list[CombinatorialSplit], *, n_groups: int
) -> list[tuple[int, ...]]:
    """Path j -> for each of the ``n_groups`` groups, the split whose OOS piece fills it
    (the same assignment rule as :func:`reconstruct_cpcv_paths`)."""
    splits_of = [[i for i, s in enumerate(splits) if g in s.test_groups] for g in range(n_groups)]
    n_paths = len(splits_of[0])
    return [tuple(splits_of[g][j] for g in range(n_groups)) for j in range(n_paths)]
