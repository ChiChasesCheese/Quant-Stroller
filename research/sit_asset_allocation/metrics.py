"""Portfolio performance metrics matching the SIT paper / official eval."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd


def compute_metrics(daily_rets: np.ndarray | pd.Series, ann: int = 252) -> dict[str, float]:
    """Annualized Sharpe / Sortino / MDD / wealth factor from daily simple returns."""
    rets = np.asarray(daily_rets, dtype=float)
    rets = rets[np.isfinite(rets)]
    if rets.size == 0:
        nan = float("nan")
        return {
            "Sharpe": nan,
            "Sortino": nan,
            "MaxDrawdown": nan,
            "AnnualReturn": nan,
            "AnnualVol": nan,
            "FinalWealthFactor": nan,
            "WinRate": nan,
        }
    eq = np.cumprod(1.0 + rets)
    peak = np.maximum.accumulate(np.concatenate([[1.0], eq]))
    # drawdown vs running peak of equity (start at 1.0)
    eq_full = np.concatenate([[1.0], eq])
    peak = np.maximum.accumulate(eq_full)
    max_dd = float(np.max((peak - eq_full) / (peak + 1e-12)))
    fin_wf = float(eq[-1])
    sharpe = float((rets.mean() / (rets.std() + 1e-12)) * math.sqrt(ann))
    neg = rets[rets < 0]
    neg_std = float(neg.std() + 1e-12) if neg.size else 1e-12
    sortino = float((rets.mean() / neg_std) * math.sqrt(ann))
    ann_ret = float(fin_wf ** (ann / len(rets)) - 1.0)
    ann_vol = float(rets.std() * math.sqrt(ann))
    return {
        "Sharpe": sharpe,
        "Sortino": sortino,
        "MaxDrawdown": max_dd,
        "AnnualReturn": ann_ret,
        "AnnualVol": ann_vol,
        "FinalWealthFactor": fin_wf,
        "WinRate": float((rets > 0).mean()),
    }
