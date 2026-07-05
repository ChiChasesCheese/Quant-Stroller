"""Data-health layer: cross-source reconciliation + whole-store batch audit (slice 1).

``quant.data.quality.audit_bars`` vets ONE series from ONE source; this module adds the
missing halves the BACKLOG names:

* :func:`reconcile_series` — the same symbol from two vendors must have near-identical
  RETURN series. A divergence on specific days is the fingerprint of an adjustment-basis
  mismatch (one source adjusted a dividend/split, the other didn't); a constant PRICE
  ratio far from 1 is a unit/scale drift (the ``^TNX`` x10 class of bug). Returns catch
  the first, the level ratio catches the second — you need both.
* :func:`batch_audit` — run ``audit_bars`` over every committed symbol under a
  ``CsvBarStore`` root and summarize one row per symbol (the 定期巡检 core; the CLI and a
  scheduler flow are thin wrappers over this).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.core.symbols import Symbol
from quant.data.quality import Severity, audit_bars


@dataclass(frozen=True)
class ReconcileReport:
    """Two-source comparison for one symbol.

    Attributes:
        n_common: number of shared RETURN observations compared.
        price_ratio: median level ratio ``b/a`` on shared days (1.0 = same unit/scale).
        return_corr: correlation of the shared daily returns.
        return_max_diff: largest absolute daily-return difference.
        n_mismatch_days: shared days whose return difference exceeds the tolerance.
        worst_days: those days, worst first — the adjustment-mismatch fingerprint.
        ok: enough overlap, zero mismatch days, and a ~1.0 price ratio.
    """

    n_common: int
    price_ratio: float
    return_corr: float
    return_max_diff: float
    n_mismatch_days: int
    worst_days: list[pd.Timestamp] = field(default_factory=list)
    ok: bool = False


def reconcile_series(
    a: pd.Series,
    b: pd.Series,
    *,
    return_tol: float = 1e-4,
    ratio_tol: float = 0.01,
    min_common: int = 30,
) -> ReconcileReport:
    """Reconcile the same symbol's price series from two sources (see module docstring)."""
    common = a.index.intersection(b.index)
    pa = a.reindex(common).astype(float)
    pb = b.reindex(common).astype(float)
    ra = pa.pct_change().dropna()
    rb = pb.pct_change().dropna()
    shared = ra.index.intersection(rb.index)
    diff = (ra.reindex(shared) - rb.reindex(shared)).abs()
    n_common = len(shared)

    ratio = float((pb / pa).median()) if len(common) else float("nan")
    corr = float(ra.reindex(shared).corr(rb.reindex(shared))) if n_common >= 2 else float("nan")
    max_diff = float(diff.max()) if n_common else float("nan")
    mismatch = diff[diff > return_tol].sort_values(ascending=False)
    ok = (
        n_common >= min_common
        and len(mismatch) == 0
        and np.isfinite(ratio)
        and abs(ratio - 1.0) <= ratio_tol
    )
    return ReconcileReport(
        n_common=n_common,
        price_ratio=ratio,
        return_corr=corr,
        return_max_diff=max_diff,
        n_mismatch_days=len(mismatch),
        worst_days=list(mismatch.index),
        ok=bool(ok),
    )


def batch_audit(
    *,
    root: Path | str | None = None,
    market: str = "us",
    kind: str = "stock",
    timeframe: str = "1d",
    **audit_kwargs: Any,
) -> pd.DataFrame:
    """Audit every committed ``<market>/<kind>`` symbol under a CsvBarStore root.

    One row per symbol: ``symbol / severity`` (the report's worst level) / ``worst_check``
    (the first check at that level, ``-`` when everything is ok) / ``n_bars / first / last``.
    ``audit_kwargs`` forwards to :func:`quant.data.quality.audit_bars` (threshold tuning).
    Sorted worst-first so the broken series float to the top of the report.
    """
    from quant.data.storage.csv_store import CsvBarStore

    store = CsvBarStore(root=root)
    base = Path(store.root) / market / kind
    rows: list[dict[str, object]] = []
    order = {"fail": 0, "warn": 1, "ok": 2}
    if base.is_dir():
        for code_dir in sorted(p for p in base.iterdir() if p.is_dir()):
            sym = Symbol(market=market, kind=kind, code=code_dir.name)
            bars = store.read_bars(sym, timeframe)
            if bars.empty:
                continue
            report = audit_bars(bars, symbol=sym, timeframe=timeframe, **audit_kwargs)
            worst = report.worst
            first_bad = (
                next((c.name for c in report.checks if c.severity is worst), "-")
                if worst is not Severity.OK
                else "-"
            )
            rows.append(
                {
                    "symbol": str(sym),
                    "severity": worst.value,
                    "worst_check": first_bad,
                    "n_bars": len(bars),
                    "first": bars["ts"].min(),
                    "last": bars["ts"].max(),
                }
            )
    frame = pd.DataFrame(rows)
    if frame.empty:
        return frame
    frame["_ord"] = frame["severity"].map(order)
    return frame.sort_values(["_ord", "symbol"]).drop(columns="_ord").reset_index(drop=True)


@dataclass(frozen=True)
class ScaleDrift:
    """A sustained unit/scale re-platform inside ONE source's history.

    Attributes:
        date: first bar at the new level.
        factor: median(level after) / median(level before) — ~10 for a x10 unit change.
    """

    date: pd.Timestamp
    factor: float


def scale_drift(
    prices: pd.Series,
    *,
    min_factor: float = 5.0,
    confirm: int = 10,
) -> ScaleDrift | None:
    """Detect an upstream unit change WITHIN one series (the single-source ^TNX x10 form).

    A vendor switching units mid-history shows up as one enormous "return" after which the
    level STAYS on the new plateau; a bad print of the same size reverts next bar. So the
    test is two-part: a single-day level jump of at least ``min_factor`` (either direction),
    CONFIRMED by the median of the next ``confirm`` bars sitting on the new plateau relative
    to the median of the ``confirm`` bars before. Returns the first such re-platform, or
    ``None`` (clean series and spike-reversals both pass).
    """
    px = prices.dropna().astype(float)
    if len(px) < 2 * confirm + 2:
        return None
    ratio = (px / px.shift(1)).to_numpy()
    log_min = np.log(min_factor)
    for i in range(confirm, len(px) - confirm):
        r = ratio[i]
        if not np.isfinite(r) or r <= 0 or abs(np.log(r)) < log_min:
            continue
        before = float(np.median(px.iloc[i - confirm : i]))
        after = float(np.median(px.iloc[i : i + confirm]))
        if before <= 0:
            continue
        factor = after / before
        if abs(np.log(factor)) >= log_min:  # plateau confirmed, not a one-bar spike
            return ScaleDrift(date=px.index[i], factor=float(factor))
    return None
