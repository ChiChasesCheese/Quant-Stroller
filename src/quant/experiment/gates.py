"""Robustness gates. Each returns a GateResult (OK/WARN/FAIL); the harness blocks on FAIL."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from quant.data.quality import Severity


@dataclass
class GateResult:
    name: str
    severity: Severity
    message: str
    detail: dict[str, Any] = field(default_factory=dict)


def truncation_invariance_gate(
    signal_fn: Callable[[pd.DataFrame], pd.DataFrame],
    close: pd.DataFrame,
    *,
    truncate: int = 20,
    tol: float = 1e-9,
) -> GateResult:
    """Recompute the signal on a future-truncated panel; if values on the shared
    earlier dates change, the signal peeks ahead → FAIL (mechanical lookahead catch)."""
    trunc = signal_fn(close.iloc[:-truncate])
    full = signal_fn(close).loc[trunc.index]
    # A 1-bar lookahead only shows up at the truncation boundary, where the leaky
    # value is finite in `full` but NaN in `trunc` (the future bar it needed was
    # removed). So a flip in NaN-pattern on shared dates is itself a lookahead tell;
    # deeper leaks also drift the values where both are finite.
    finite_mismatch = int((full.notna().to_numpy() != trunc.notna().to_numpy()).sum())
    both = full.notna() & trunc.notna()
    vdiff = (full - trunc).abs().where(both)
    max_diff = float(np.nanmax(vdiff.to_numpy())) if bool(both.to_numpy().any()) else 0.0
    if finite_mismatch > 0 or max_diff > tol:
        return GateResult(
            "truncation_invariance",
            Severity.FAIL,
            f"signal changes when future bars removed (NaN-flips={finite_mismatch}, "
            f"max value diff={max_diff:.2e}) — lookahead",
            {"finite_mismatch": finite_mismatch, "max_diff": max_diff},
        )
    return GateResult("truncation_invariance", Severity.OK, "no lookahead", {"max_diff": max_diff})


def data_quality_gate(close: pd.DataFrame, *, max_abs_return: float = 0.5) -> GateResult:
    """Post-clean safety net: any remaining |daily return| > threshold is corrupt data."""
    rets = close.pct_change()
    bad = int((rets.abs() > max_abs_return).to_numpy().sum())
    if bad:
        return GateResult(
            "data_quality",
            Severity.FAIL,
            f"{bad} bars with |return|>{max_abs_return:.0%} — uncleaned corrupt ticks",
            {"n_bad": bad},
        )
    return GateResult("data_quality", Severity.OK, "no extreme returns", {"n_bad": 0})
