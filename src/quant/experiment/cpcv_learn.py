"""CPCV x learner: one call turns a supervised learner into a *distribution* of OOS paths.

:func:`quant.experiment.splits.combinatorial_purged_split` and
:func:`reconstruct_cpcv_paths` were exported but nothing in ``src`` called them — every
evaluation loop hand-rolled its own single-path yearly protocol. This module is their first
consumer. For every C(N,k) purged/embargoed split the learner is fitted on the train part and
scored on the test part; the per-split pieces are stitched into the C(N-1,k-1) full-timeline
paths, so IC / R² become a spread over paths instead of one fragile number, and the same
pieces feed :func:`quant.experiment.overfitting.cpcv_pbo` for a PBO across learner configs.

What a caller must know:

* ``X`` may contain NaN features (the learner imputes with training stats); rows with NaN
  ``y`` are excluded from training but still receive a prediction;
* ``embargo`` must be at least the label horizon so a forward label cannot straddle a
  train/test edge — the harness convention, not a default this module can pick for you;
* ``sample_weight`` (e.g. :func:`quant.model.weights.uniqueness_weights`) is subset to each
  split's training rows and forwarded to the learner.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

from quant.experiment.overfitting import cpcv_pbo
from quant.experiment.splits import (
    CombinatorialSplit,
    combinatorial_purged_split,
    reconstruct_cpcv_paths,
)
from quant.model.learners import ModelSpec, fit_predict


@dataclass
class CPCVPrediction:
    """OOS predictions of one learner on one target, as CPCV paths."""

    splits: list[CombinatorialSplit]
    split_preds: list[pd.Series]  # parallel to ``splits``, indexed by each split's test dates
    paths: list[pd.Series]  # C(N-1,k-1) full-timeline prediction paths
    path_splits: list[np.ndarray]  # per path: which split produced each row's prediction
    importance: dict[str, float]  # split-averaged, normalised to sum 1

    @property
    def mean_path(self) -> pd.Series:
        """Average prediction across paths — one series when a single stream is needed."""
        return pd.concat(self.paths, axis=1).mean(axis=1)

    def path_ic(self, actual: pd.Series, *, stride: int = 1) -> pd.Series:
        """Spearman IC of each path against ``actual`` (``stride`` > 1 = non-overlapping rows)."""
        out = []
        for p in self.paths:
            a = actual.reindex(p.index)
            m = p.notna() & a.notna()
            pp, aa = p[m].iloc[::stride], a[m].iloc[::stride]
            out.append(float(spearmanr(pp, aa).statistic) if len(pp) >= 10 else float("nan"))
        return pd.Series(out, name="ic")

    def path_r2(self, actual: pd.Series) -> pd.Series:
        """OOS R² of each path against the path's own mean (the strict, zero-model benchmark)."""
        out = []
        for p in self.paths:
            a = actual.reindex(p.index)
            m = p.notna() & a.notna()
            pp, aa = p[m], a[m]
            sst = float(((aa - aa.mean()) ** 2).sum())
            out.append(1.0 - float(((aa - pp) ** 2).sum()) / sst if sst > 0 else float("nan"))
        return pd.Series(out, name="r2")


def _path_split_assignment(
    index: pd.DatetimeIndex, splits: list[CombinatorialSplit]
) -> list[np.ndarray]:
    """Mirror of ``reconstruct_cpcv_paths``' stitching, recording the split id per row."""
    n_groups = 1 + max(g for s in splits for g in s.test_groups)
    group_pos = np.array_split(np.arange(len(index)), n_groups)
    splits_of = [[i for i, s in enumerate(splits) if g in s.test_groups] for g in range(n_groups)]
    n_paths = len(splits_of[0])
    out = []
    for j in range(n_paths):
        arr = np.empty(len(index), dtype=int)
        for g in range(n_groups):
            arr[group_pos[g]] = splits_of[g][j]
        out.append(arr)
    return out


def cpcv_predict(
    x: pd.DataFrame,
    y: pd.Series,
    spec: ModelSpec,
    *,
    n_groups: int = 6,
    n_test_groups: int = 2,
    embargo: int,
    sample_weight: pd.Series | None = None,
    device: str = "cpu",
    seed: int = 7,
    min_train: int = 50,
    _spy: Callable[[tuple[pd.DatetimeIndex, pd.DatetimeIndex]], None] | None = None,
    _spy_weight: Callable[[np.ndarray], None] | None = None,
) -> CPCVPrediction:
    """Fit ``spec`` on every CPCV split of ``x.index``; return the stitched OOS paths."""
    index = pd.DatetimeIndex(x.index)
    splits = combinatorial_purged_split(
        index, n_groups=n_groups, n_test_groups=n_test_groups, embargo=embargo
    )
    names = [str(c) for c in x.columns]
    yy = y.reindex(index)
    split_preds: list[pd.Series] = []
    imp_acc: dict[str, float] = {}
    for s in splits:
        train_idx = s.train[yy.reindex(s.train).notna().to_numpy()]
        if len(train_idx) < min_train:
            split_preds.append(pd.Series(np.nan, index=s.test))
            continue
        if _spy is not None:
            _spy((train_idx, s.test))
        w = None
        if sample_weight is not None:
            w = sample_weight.reindex(train_idx).fillna(0.0).to_numpy(dtype=float)
            if _spy_weight is not None:
                _spy_weight(w)
        fr = fit_predict(
            spec,
            x.loc[train_idx].to_numpy(dtype=float),
            yy.loc[train_idx].to_numpy(dtype=float),
            x.loc[s.test].to_numpy(dtype=float),
            names,
            sample_weight=w,
            device=device,
            seed=seed,
        )
        split_preds.append(pd.Series(fr.pred, index=s.test))
        for k, v in fr.importance.items():
            imp_acc[k] = imp_acc.get(k, 0.0) + v
    paths = reconstruct_cpcv_paths(index, splits, split_preds)
    total = sum(imp_acc.values()) or 1.0
    return CPCVPrediction(
        splits=splits,
        split_preds=split_preds,
        paths=paths,
        path_splits=_path_split_assignment(index, splits),
        importance={k: v / total for k, v in imp_acc.items()},
    )


def cpcv_pbo_from_predictions(
    preds: dict[str, CPCVPrediction],
    forward_return: pd.Series,
    *,
    n_groups: int = 6,
    n_test_groups: int = 2,
    embargo: int = 0,
) -> dict[str, Any]:
    """PBO across learner configs: each config's stream = ``sign(mean-path prediction) x fwd``.

    ``forward_return`` is the outcome a unit position on the prediction's sign would earn; the
    configs are the dict keys. Delegates the logit-rank machinery to
    :func:`quant.experiment.overfitting.cpcv_pbo` so the number is comparable with the sweep
    PBOs already in the ledger.
    """
    cols = {}
    for name, cp in preds.items():
        mp = cp.mean_path
        cols[name] = np.sign(mp) * forward_return.reindex(mp.index)
    matrix = pd.DataFrame(cols).dropna(how="any")
    return cpcv_pbo(matrix, n_groups=n_groups, n_test_groups=n_test_groups, embargo=embargo)
