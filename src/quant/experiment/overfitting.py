"""Probability of Backtest Overfitting (PBO) via CSCV.

Bailey, Borwein, Lopez de Prado & Zhu (2017), "The Probability of Backtest Overfitting"
(J. Computational Finance). Complements the Deflated Sharpe gate: DSR discounts the single
best Sharpe by how many configs were tried; PBO asks a different question of a whole SWEEP —
how often does the IN-SAMPLE-best configuration land BELOW the median OUT-OF-SAMPLE? A high
PBO means the sweep's winner is selected for in-sample luck that reverses out of sample.

CSCV: split time into S even blocks, take every way of choosing S/2 as in-sample (the rest
out-of-sample), pick the IS-best config, measure its OOS relative rank, logit-transform, and
report the fraction of splits where the IS-best is below the OOS median (logit <= 0)."""

from __future__ import annotations

from itertools import combinations

import numpy as np
import pandas as pd


def _col_sharpe(block: pd.DataFrame) -> pd.Series:
    sd = block.std(ddof=0)
    return (block.mean() / sd.replace(0.0, np.nan)).fillna(0.0)


def probability_of_backtest_overfitting(
    returns_matrix: pd.DataFrame, *, n_splits: int = 16
) -> dict[str, object]:
    """PBO for a matrix of per-config return streams (rows = time, columns = configurations).

    Returns the PBO (0 = no overfitting, ~0.5 = pure luck, ->1 = the IS winner systematically
    reverses OOS), the (evened) split count, and the number of configs."""
    m = returns_matrix.dropna(how="any")
    if m.shape[1] < 2 or len(m) < 4:
        return {"pbo": float("nan"), "n_splits": 0, "n_configs": int(m.shape[1])}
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
        rank = float(oos.rank().loc[n_star] / (len(oos) + 1))  # OOS relative rank of IS-best
        rank = min(max(rank, 1e-6), 1 - 1e-6)
        lambdas.append(float(np.log(rank / (1 - rank))))  # logit
    arr = np.array(lambdas)
    return {"pbo": float((arr <= 0).mean()), "n_splits": s, "n_configs": int(m.shape[1])}
