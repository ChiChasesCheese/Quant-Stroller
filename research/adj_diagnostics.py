"""One-off adjustment-divergence diagnostics (qs-thq — NVDA canonical-suspect class).

Moved out of ``quant.data.reconcile`` at qs-6yyk.22: zero ``src/`` consumers, only
``research/diagnose_nvda_adj.py`` (and, historically, the qs-thq investigation) ever called
these — a one-shot root-cause toolkit for a specific vendor-adjustment investigation, not a
reusable library seam. ``quant.data.reconcile.reconcile_domain``/``SourceRef`` (the actual
cross-source reconciliation engine, still used by ``research/xsource_us_eod_reconcile.py``) is
untouched — this module is downstream of it, not a replacement.

Three pieces:

* :func:`diagnose_adj_divergence` — clusters return-divergence days between two sources and
  hypothesizes the adjustment-bug class (dividend/split/policy-drift/sparse).
* :func:`check_split_boundary` — ground-truths one series against a *known*, publicly-documented
  split's effective date (no cross-vendor comparison needed).
* :func:`ohlc_close_adj_consistency` — detects a single frame mixing raw OHLC with an
  already-adjusted ``close`` (the NVDA baseline-cache smoking gun this investigation started
  from).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from quant.data.health import _to_returns as _to_close_returns

# ---------------------------------------------------------------------------
# Adj-divergence diagnosis (qs-thq — NVDA canonical-suspect class)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DivergenceCluster:
    """A contiguous (gap-tolerant) run of return-divergence days between two sources."""

    start: str
    end: str
    n_days: int
    median_abs_diff: float
    max_abs_diff: float
    hypothesis: str  # dividend_like | split_ratio_mismatch | level_policy_drift | sparse_ticks


@dataclass
class AdjDivergenceDiagnosis:
    """Root-cause sketch for a canonical↔corroborator return mismatch."""

    symbol: str
    left: str
    right: str
    n_divergent: int
    first_divergent: str | None
    clusters: list[DivergenceCluster] = field(default_factory=list)
    summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "left": self.left,
            "right": self.right,
            "n_divergent": self.n_divergent,
            "first_divergent": self.first_divergent,
            "clusters": [
                {
                    "start": c.start,
                    "end": c.end,
                    "n_days": c.n_days,
                    "median_abs_diff": round(c.median_abs_diff, 6),
                    "max_abs_diff": round(c.max_abs_diff, 6),
                    "hypothesis": c.hypothesis,
                }
                for c in self.clusters
            ],
            "summary": self.summary,
        }


def _classify_cluster(abs_diffs: np.ndarray) -> str:
    """Heuristic cause label for one divergence cluster (hermetic, no vendor knowledge)."""
    n = len(abs_diffs)
    med = float(np.median(abs_diffs))
    mx = float(np.max(abs_diffs))
    # One-shot (or tiny) huge jump ≈ forgotten split on one side.
    if n <= 3 and mx >= 0.20:
        return "split_ratio_mismatch"
    # Dense multi-day drift with moderate magnitude ≈ mid-history adj-policy change.
    if n >= 10 and med >= 0.001:
        return "level_policy_drift"
    # Sparse small-to-medium spikes ≈ dividend-adjustment mismatch.
    if n <= 8 and med < 0.05:
        return "dividend_like"
    return "sparse_ticks"


def diagnose_adj_divergence(
    a: pd.DataFrame | pd.Series,
    b: pd.DataFrame | pd.Series,
    *,
    symbol: str = "",
    left: str = "a",
    right: str = "b",
    threshold: float = 0.002,
    gap_days: int = 10,
) -> AdjDivergenceDiagnosis:
    """Cluster return-divergence days and hypothesize the adjustment-bug class.

    Used after :func:`quant.data.reconcile.reconcile_domain` flags a pair (e.g. NVDA
    eodhd↔fmp from 2016-05): dense post-onset clusters → ``level_policy_drift``; periodic
    small spikes → ``dividend_like``; one large jump → ``split_ratio_mismatch``.
    """
    ra, rb = _to_close_returns(a), _to_close_returns(b)
    joined = pd.concat([ra, rb], axis=1, join="inner", keys=["a", "b"]).dropna()
    if joined.empty:
        return AdjDivergenceDiagnosis(
            symbol=symbol,
            left=left,
            right=right,
            n_divergent=0,
            first_divergent=None,
            summary="no overlap — cannot diagnose",
        )
    diff = (joined["a"] - joined["b"]).abs()
    divergent = diff[diff > threshold].sort_index()
    if divergent.empty:
        return AdjDivergenceDiagnosis(
            symbol=symbol,
            left=left,
            right=right,
            n_divergent=0,
            first_divergent=None,
            summary=f"{left}↔{right} returns agree (no |Δret|>{threshold})",
        )

    dates = list(pd.DatetimeIndex(divergent.index))
    clusters: list[DivergenceCluster] = []
    start_i = 0
    for i in range(1, len(dates) + 1):
        boundary = i == len(dates) or (dates[i] - dates[i - 1]).days > gap_days
        if not boundary:
            continue
        chunk_idx = dates[start_i:i]
        chunk_vals = divergent.loc[chunk_idx].to_numpy(dtype=float)
        hyp = _classify_cluster(chunk_vals)
        clusters.append(
            DivergenceCluster(
                start=str(chunk_idx[0].date()),
                end=str(chunk_idx[-1].date()),
                n_days=len(chunk_idx),
                median_abs_diff=float(np.median(chunk_vals)),
                max_abs_diff=float(np.max(chunk_vals)),
                hypothesis=hyp,
            )
        )
        start_i = i

    first = str(dates[0].date())
    dominant = max(clusters, key=lambda c: c.n_days)
    summary = (
        f"{symbol or '?'} {left}↔{right}: {len(divergent)} divergent days from {first}; "
        f"dominant cluster {dominant.start}→{dominant.end} "
        f"(n={dominant.n_days}, hyp={dominant.hypothesis})"
    )
    return AdjDivergenceDiagnosis(
        symbol=symbol,
        left=left,
        right=right,
        n_divergent=len(divergent),
        first_divergent=first,
        clusters=clusters,
        summary=summary,
    )


@dataclass
class SplitBoundaryCheck:
    """Ground-truth check: does an adjusted close series stay continuous across a *known*,
    publicly-documented split's effective date?

    A correctly split-adjusted series folds the ratio into every date, so the close-to-close
    return on the effective date should look like an ordinary trading day. A vendor that
    forgot the split (raw print crossing the boundary unadjusted) or double-applied it would
    instead show a huge one-day return close to ``-(1 - 1/factor)`` or ``(factor - 1)`` — e.g.
    for NVDA's 10-for-1 (2024-06-10) that is -90% or +900%. This is independent of any other
    vendor: it only needs the public fact (date, factor) and one series.
    """

    date: str
    factor: float
    ret_on_date: float | None
    max_abs_ret_window: float | None
    consistent: bool
    note: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "date": self.date,
            "factor": self.factor,
            "ret_on_date": self.ret_on_date,
            "max_abs_ret_window": self.max_abs_ret_window,
            "consistent": self.consistent,
            "note": self.note,
        }


def check_split_boundary(
    bars: pd.DataFrame | pd.Series,
    date: str,
    factor: float,
    *,
    window_days: int = 3,
    anomaly_tol: float = 0.20,
) -> SplitBoundaryCheck:
    """Check one known split's effective ``date`` against an adjusted ts/close series.

    ``factor`` is the public split ratio (e.g. ``10.0`` for NVDA's 2024-06-10 10-for-1);
    it is used only to size the phantom-jump signature we are ruling out, not compared
    against a computed ratio (a correctly-adjusted series should show **no** trace of it).
    ``anomaly_tol`` is a generous per-day-return ceiling (20%) — well above ordinary NVDA
    daily volatility but far below the ``factor``-sized jump a real bug would leave.
    """
    close = pd.Series(
        bars["close"].to_numpy(dtype=float) if isinstance(bars, pd.DataFrame) else bars.to_numpy(),
        index=pd.DatetimeIndex(bars["ts"] if isinstance(bars, pd.DataFrame) else bars.index),
    ).sort_index()
    ret = close.pct_change().dropna()
    target = pd.Timestamp(date, tz=ret.index.tz)
    pos = ret.index.searchsorted(target)
    nearest_idx = ret.index[pos] if len(ret) and pos < len(ret) else None
    on_date = float(ret.loc[nearest_idx]) if nearest_idx is not None else None
    lo, hi = target - pd.Timedelta(days=window_days), target + pd.Timedelta(days=window_days)
    window = ret[(ret.index >= lo) & (ret.index <= hi)]
    max_abs = float(window.abs().max()) if len(window) else None
    if max_abs is None:
        return SplitBoundaryCheck(
            date=date,
            factor=factor,
            ret_on_date=on_date,
            max_abs_ret_window=None,
            consistent=False,
            note="no bars in window — cannot check",
        )
    consistent = max_abs < anomaly_tol
    note = f"max|ret| in ±{window_days}d = {max_abs:.4f} " + (
        "(ordinary day — split correctly folded in)"
        if consistent
        else f"(phantom jump — inconsistent with a {factor:g}:1 split being pre-adjusted)"
    )
    return SplitBoundaryCheck(
        date=date,
        factor=factor,
        ret_on_date=on_date,
        max_abs_ret_window=max_abs,
        consistent=consistent,
        note=note,
    )


def ohlc_close_adj_consistency(
    bars: pd.DataFrame,
    *,
    historical_frac: float = 0.75,
    mixed_ratio_ceil: float = 0.15,
    recent_ratio_floor: float = 0.7,
) -> dict[str, Any]:
    """Detect mixed adjustment axes: raw OHLC + fully-adjusted ``close`` in one frame.

    Baseline-cache NVDA shows historical ``close / OHLC_mid ≈ 1/40`` (post 4:1 x 10:1) while
    recent bars sit near 1.0 — a single-source smoking gun that close and OHLC do not share
    an adjustment policy. Does **not** replace three-source recon; it only flags local bars.
    """
    need = {"ts", "open", "high", "low", "close"}
    missing = need - set(bars.columns)
    if missing:
        raise ValueError(f"bars missing column(s): {sorted(missing)}")
    df = bars.sort_values("ts").reset_index(drop=True)
    mid = (df["open"].astype(float) + df["high"].astype(float) + df["low"].astype(float)) / 3.0
    ratio = (df["close"].astype(float) / mid.replace(0, np.nan)).dropna()
    if ratio.empty:
        return {
            "mixed_adj_axes": False,
            "historical_median_ratio": float("nan"),
            "recent_median_ratio": float("nan"),
            "n": 0,
        }
    cut = max(1, int(len(ratio) * historical_frac))
    hist = ratio.iloc[:cut]
    recent = ratio.iloc[cut:]
    hist_med = float(hist.median())
    recent_med = float(recent.median()) if len(recent) else hist_med
    # Flag when historical close≪OHLC (fully-adj close vs raw OHLC) AND either the
    # recent window has healed toward 1.0 or the ratio has climbed >=2x (e.g. after
    # one of several splits lands in the window — baseline NVDA hist~1/40, recent~1/10).
    climbed = recent_med / max(hist_med, 1e-12) >= 2.0
    mixed = hist_med < mixed_ratio_ceil and (recent_med >= recent_ratio_floor or climbed)
    return {
        "mixed_adj_axes": mixed,
        "historical_median_ratio": hist_med,
        "recent_median_ratio": recent_med,
        "n": len(ratio),
    }
