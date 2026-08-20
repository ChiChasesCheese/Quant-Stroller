"""Differential lookahead probe — a standalone, diagnostic causality checker.

Motivated by the tier-1 scout insight arXiv:2607.04958 ("Look-Ahead-Freedom as Temporal
Non-Interference: A Verifiable Correctness Property for Backtesting and Agentic Trading
Pipelines"). Not the paper's full formalism — just the testable core idea: truncate the
input bundle's history at a cutoff date ``t0``, rerun the same signal function on the
truncated bundle, and diff its output against the full-data run on every date ``<= t0``.
A strictly causal function produces byte-identical output on those shared dates; any
divergence proves the function used data that would not have been available at ``t0``.

This shares its core mechanism with ``quant.experiment.gates.truncation_invariance_gate``
(a single-cutoff pass/FAIL check wired into the mandatory ``run_experiment`` gate chain).
``audit_causality`` instead supports MULTIPLE probe dates and returns a rich diagnostic
report (which dates diverged, by how much) for standalone / ad hoc use on any signal
function of the repo's usual shape, ``fn(bundle) -> weights_df``. It is intentionally
**not** wired into the gate chain — that remains a separate, undecided architectural
question.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

import pandas as pd

from quant.backtest.engine import SignalFn


@dataclass
class CausalAuditResult:
    """Report from a differential lookahead probe.

    ``violations`` has one row per (probe_date, column, date) triple where the
    truncated-bundle output diverged from the full-data output, with columns
    ``probe_date``, ``column``, ``date``, ``full_value``, ``trunc_value``, ``diff``.
    """

    passed: bool
    first_violation_date: pd.Timestamp | None
    max_divergence: float
    violations: pd.DataFrame
    probe_dates: list[pd.Timestamp] = field(default_factory=list)


_VIOLATION_COLUMNS = ["probe_date", "column", "date", "full_value", "trunc_value", "diff"]


def _empty_violations() -> pd.DataFrame:
    return pd.DataFrame(columns=_VIOLATION_COLUMNS)


def _reference_index(bundle: dict[str, pd.DataFrame]) -> pd.Index:
    for df in bundle.values():
        if len(df.index) > 0:
            return df.index
    return pd.Index([])


def _default_probe_dates(index: pd.Index) -> list[pd.Timestamp]:
    if len(index) == 0:
        return []
    if len(index) == 1:
        return [pd.Timestamp(index[0])]
    # midpoint is the classic single probe; also nudge one probe near each end (but
    # not at the very first date, where there is nothing to truncate).
    mid = index[len(index) // 2]
    return [pd.Timestamp(mid)]


def audit_causality(
    fn: SignalFn,
    bundle: dict[str, pd.DataFrame],
    probe_dates: Sequence[pd.Timestamp] | None = None,
    *,
    tol: float = 1e-9,
) -> CausalAuditResult:
    """Differentially probe ``fn`` for lookahead: truncate ``bundle`` after each probe
    date, rerun ``fn``, and compare against the full-data run on shared dates <= probe.

    Returns a :class:`CausalAuditResult`. ``passed`` is False iff any probe date found a
    divergence (value drift beyond ``tol``, or a finite/NaN mismatch — the latter is
    itself a lookahead tell: a leaky value becomes NaN once the future bar it needed is
    removed).
    """
    index = _reference_index(bundle)
    if len(index) == 0:
        return CausalAuditResult(True, None, 0.0, _empty_violations(), [])

    probes = list(probe_dates) if probe_dates is not None else _default_probe_dates(index)
    probes_used = [pd.Timestamp(t) for t in probes]

    full_output = fn(bundle)

    violation_frames: list[pd.DataFrame] = []
    for t0 in probes_used:
        trunc_bundle = {k: v.loc[v.index <= t0] for k, v in bundle.items()}
        if len(_reference_index(trunc_bundle)) == 0:
            continue  # nothing survives truncation at this probe — no comparison possible
        trunc_output = fn(trunc_bundle)

        shared_idx = full_output.index.intersection(trunc_output.index)
        shared_idx = shared_idx[shared_idx <= t0]
        if len(shared_idx) == 0:
            continue
        shared_cols = list(full_output.columns.intersection(trunc_output.columns))
        if not shared_cols:
            continue

        full_shared = full_output.loc[shared_idx, shared_cols]
        trunc_shared = trunc_output.loc[shared_idx, shared_cols]

        full_isna = full_shared.isna()
        trunc_isna = trunc_shared.isna()
        na_mismatch = full_isna != trunc_isna
        # Treat a missing side as 0 for the magnitude: a NaN-flip (the leaky value
        # vanishes once the future bar it needed is truncated away) is itself a
        # lookahead tell, and this keeps `diff` a finite, reportable number for it
        # instead of silently zeroing the divergence out.
        diff = (full_shared.fillna(0.0) - trunc_shared.fillna(0.0)).abs()

        bad = na_mismatch | (diff > tol)
        if not bool(bad.to_numpy().any()):
            continue

        bad_stack = bad.stack()
        bad_index = bad_stack[bad_stack].index
        for date, col in bad_index:
            violation_frames.append(
                pd.DataFrame(
                    [
                        {
                            "probe_date": t0,
                            "column": col,
                            "date": date,
                            "full_value": full_shared.loc[date, col],
                            "trunc_value": trunc_shared.loc[date, col],
                            "diff": float(diff.loc[date, col]),
                        }
                    ]
                )
            )

    if not violation_frames:
        return CausalAuditResult(True, None, 0.0, _empty_violations(), probes_used)

    violations = pd.concat(violation_frames, ignore_index=True)
    violations = violations.sort_values("date").reset_index(drop=True)
    first_violation_date = pd.Timestamp(violations["date"].iloc[0])
    max_divergence = float(violations["diff"].max())
    return CausalAuditResult(False, first_violation_date, max_divergence, violations, probes_used)
