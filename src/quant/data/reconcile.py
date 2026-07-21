"""Systematic cross-source reconciliation — the multi-vendor agreement layer.

Same-domain cross-validation as a best practice: for a domain (US EOD, macro, funding,
fundamentals) with one **canonical** source and N **independent** corroborators, reconcile the
canonical against each corroborator via :func:`quant.data.health.cross_source_reconcile`
(returns-aligned, adjustment-aware) and aggregate into a domain report. A divergence cluster =
a vendor adjustment bug — the MO Kraft/PMI spinoff / WMT 3:1 split class the EODHD notes document.

**Independence is the discipline**: ``yfinance`` and ``yahoo_chart`` share the Yahoo backend, so
they are NOT independent and cannot corroborate each other; EODHD is the independent second
source that catches Yahoo's pollution, FMP a third tie-breaker. With ≥2 corroborators the engine
can *attribute* a divergence: canonical disagreeing with a majority ⇒ the canonical is suspect;
canonical disagreeing with only one ⇒ that corroborator is suspect.

The engine is a pure orchestrator over ``cross_source_reconcile`` with **injectable** per-source
fetchers (``code → ts/close`` bars on a common adjusted basis), so it is hermetically testable
and reusable by the warehouse monitor / cron. See
``docs/superpowers/specs/2026-07-19-cross-source-reconciliation-design.md``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
from loguru import logger

from quant.data.health import ReconcileReport, cross_source_reconcile
from quant.data.quality import Severity


@dataclass(frozen=True)
class SourceRef:
    """A named data source: ``fetch(code)`` returns ts/close bars on a common adjusted basis."""

    name: str
    fetch: Callable[[str], pd.DataFrame]


@dataclass
class PairResult:
    """One (symbol, corroborator) reconciliation against the canonical source."""

    symbol: str
    corroborator: str
    report: ReconcileReport

    @property
    def failed(self) -> bool:
        return self.report.verdict is Severity.FAIL

    def to_dict(self) -> dict[str, Any]:
        return {"symbol": self.symbol, "corroborator": self.corroborator, **self.report.to_dict()}


@dataclass
class DomainReconcileReport:
    """Every canonical↔corroborator pair in a domain, plus attribution."""

    domain: str
    canonical: str
    corroborators: list[str]
    pairs: list[PairResult]

    def _fails_by_symbol(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for p in self.pairs:
            counts.setdefault(p.symbol, 0)
            if p.failed:
                counts[p.symbol] += 1
        return counts

    @property
    def flagged_symbols(self) -> list[str]:
        """Symbols that disagree with at least one corroborator."""
        return sorted(s for s, n in self._fails_by_symbol().items() if n > 0)

    @property
    def canonical_suspects(self) -> list[str]:
        """Symbols where the canonical disagrees with a MAJORITY of (≥2) corroborators —
        i.e. the canonical is the likely-wrong source. Needs ≥2 corroborators to attribute."""
        n_corr = len(self.corroborators)
        if n_corr < 2:
            return []
        majority = n_corr // 2 + 1  # strict majority: 2→2, 3→2, 4→3
        return sorted(s for s, n in self._fails_by_symbol().items() if n >= majority)

    def canonical_suspects_severe(
        self, *, corr_floor: float = 0.995, max_abs_diff_floor: float = 0.05
    ) -> list[str]:
        """``canonical_suspects``, but only counting a corroborator disagreement toward the
        majority when it looks like a genuine adjustment bug rather than residual noise.

        qs-thq (NVDA): the plain majority vote flags a symbol as soon as ≥2 corroborators
        each have *any* divergent day above the recon threshold — but "divergent" per-day
        just means |Δret| > 0.2%, which a handful of small legacy vendor quirks (an older
        dividend-adjustment convention, since self-corrected) can trip without the canonical
        being wrong at all. The MO Kraft/PMI spinoff class that motivated majority-vote
        attribution looks nothing like that: correlation craters (≈0.60) and max|Δret| is
        an order of magnitude larger (≈20%). Require *both* a real correlation drop and a
        real-magnitude single-day gap before letting a corroborator's fail count toward the
        canonical-suspect majority — this is what should have kept NVDA (corr ≥0.9997,
        max|Δret| ≤0.9% on both pairs) off the suspect list while still catching MO.
        """
        n_corr = len(self.corroborators)
        if n_corr < 2:
            return []
        majority = n_corr // 2 + 1
        counts: dict[str, int] = {}
        for p in self.pairs:
            counts.setdefault(p.symbol, 0)
            r = p.report
            if p.failed and (r.correlation < corr_floor or r.max_abs_diff > max_abs_diff_floor):
                counts[p.symbol] += 1
        return sorted(s for s, n in counts.items() if n >= majority)

    def to_dict(self) -> dict[str, Any]:
        return {
            "domain": self.domain,
            "canonical": self.canonical,
            "corroborators": self.corroborators,
            "n_pairs": len(self.pairs),
            "n_flagged": len(self.flagged_symbols),
            "flagged_symbols": self.flagged_symbols,
            "canonical_suspects": self.canonical_suspects,
            "canonical_suspects_severe": self.canonical_suspects_severe(),
            "pairs": [p.to_dict() for p in self.pairs],
        }

    def format(self) -> str:
        lines = [
            f"[{self.domain}] canonical={self.canonical} vs {', '.join(self.corroborators)} — "
            f"{len(self.pairs)} pairs, {len(self.flagged_symbols)} flagged"
        ]
        for p in self.pairs:
            if p.failed:
                r = p.report
                lines.append(
                    f"  FAIL {p.symbol} vs {p.corroborator}: corr={r.correlation:.5f} "
                    f"maxΔ={r.max_abs_diff:.4f} ndiv={r.n_divergent} {r.divergent_dates[:3]}"
                )
        if self.canonical_suspects:
            lines.append(f"  canonical suspects (majority disagree): {self.canonical_suspects}")
        severe = self.canonical_suspects_severe()
        if severe != self.canonical_suspects:
            lines.append(f"  canonical suspects (severe only, qs-thq gate): {severe}")
        return "\n".join(lines)


def reconcile_domain(
    domain: str,
    canonical: SourceRef,
    corroborators: list[SourceRef],
    universe: list[str],
    **recon_kwargs: Any,
) -> DomainReconcileReport:
    """Reconcile ``canonical`` against each corroborator over ``universe``.

    Fetch errors / empty frames are skipped (logged), not fatal — a missing corroborator series
    just means one fewer comparison for that symbol. ``recon_kwargs`` flow to
    :func:`cross_source_reconcile` (e.g. ``threshold``, ``corr_fail``).
    """
    pairs: list[PairResult] = []
    for code in universe:
        try:
            a = canonical.fetch(code)
        except Exception as exc:
            logger.info(
                "reconcile {}: canonical {} fetch failed for {}: {}",
                domain,
                canonical.name,
                code,
                exc,
            )
            continue
        if a is None or a.empty:
            continue
        for corr in corroborators:
            try:
                b = corr.fetch(code)
            except Exception as exc:
                logger.info(
                    "reconcile {}: {} fetch failed for {}: {}", domain, corr.name, code, exc
                )
                continue
            if b is None or b.empty:
                continue
            report = cross_source_reconcile(a, b, **recon_kwargs)
            pairs.append(PairResult(code, corr.name, report))
    return DomainReconcileReport(domain, canonical.name, [c.name for c in corroborators], pairs)


_FACT_COLS = ("ticker", "concept", "period_end", "filed_date", "value")


def reconcile_fundamentals(
    canonical: pd.DataFrame,
    corroborator: pd.DataFrame,
    *,
    name: str = "fmp",
    rel_tol: float = 0.01,
    filed_tol_days: int = 3,
    min_overlap: int = 4,
    max_divergent_share: float = 0.05,
) -> list[dict[str, Any]]:
    """Reconcile two long fact tables on ``(ticker, concept, period_end)``.

    Fundamentals carry an axis prices do not: the **disclosure timestamp**. A vendor can report
    the right number against the wrong filing date, which hands the backtest free look-ahead —
    so agreement is judged on *both* the value (relative gap beyond ``rel_tol``) and the PIT stamp
    (``|filed_a - filed_b|`` beyond ``filed_tol_days``), and a PIT-only mismatch still FAILs.

    Both frames need ``ticker/concept/period_end/filed_date/value``; returns one dict per canonical
    ticker in the same shape the warehouse monitor's 交叉验证 section renders, plus the
    fundamentals-specific ``n_pit_divergent`` / ``max_filed_lag_days``.
    """
    for label, df in (("canonical", canonical), (name, corroborator)):
        missing = [c for c in _FACT_COLS if c not in df.columns]
        if missing:
            raise ValueError(f"{label} fundamentals frame missing column(s): {', '.join(missing)}")

    keys = ["ticker", "concept", "period_end"]
    merged = canonical.merge(corroborator, on=keys, how="inner", suffixes=("_a", "_b"))
    out: list[dict[str, Any]] = []
    for ticker in sorted(canonical["ticker"].astype(str).unique()):
        m = merged[merged["ticker"].astype(str) == ticker]
        n = len(m)
        if n == 0:
            out.append(
                {
                    "symbol": ticker,
                    "corroborator": name,
                    "verdict": "skip",
                    "correlation": None,
                    "max_abs_diff": None,
                    "n_overlap": 0,
                    "n_divergent": 0,
                    "n_pit_divergent": 0,
                    "max_filed_lag_days": None,
                    "divergent_dates": [],
                }
            )
            continue
        a, b = m["value_a"].astype(float), m["value_b"].astype(float)
        rel = (a - b).abs() / b.abs().where(b.abs() > 0, 1.0)
        value_bad = rel > rel_tol
        lag = (m["filed_date_a"] - m["filed_date_b"]).abs().dt.days
        pit_bad = lag > filed_tol_days
        bad = value_bad | pit_bad
        corr = float(a.corr(b)) if n >= 3 else None
        verdict = "ok"
        if n < min_overlap or int(pit_bad.sum()) > 0 or bad.mean() > max_divergent_share:
            verdict = "fail"
        out.append(
            {
                "symbol": ticker,
                "corroborator": name,
                "verdict": verdict,
                "correlation": round(corr, 5) if corr is not None and corr == corr else None,
                "max_abs_diff": round(float((a - b).abs().max()), 4),
                "n_overlap": n,
                "n_divergent": int(value_bad.sum()),
                "n_pit_divergent": int(pit_bad.sum()),
                "max_filed_lag_days": int(lag.max()),
                "divergent_dates": [
                    str(d.date()) for d in m.loc[bad, "period_end"].sort_values()[:5]
                ],
            }
        )
    return out


# ---------------------------------------------------------------------------
# Adj-divergence diagnosis (qs-thq — NVDA canonical-suspect class)
# ---------------------------------------------------------------------------


def _to_close_returns(x: pd.DataFrame | pd.Series) -> pd.Series:
    """Close-to-close returns indexed by ts (mirrors ``health._to_returns``)."""
    if isinstance(x, pd.Series):
        return x.dropna()
    close = pd.Series(x["close"].to_numpy(), index=pd.DatetimeIndex(x["ts"]))
    return close.pct_change().dropna()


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

    Used after :func:`reconcile_domain` flags a pair (e.g. NVDA eodhd↔fmp from 2016-05):
    dense post-onset clusters → ``level_policy_drift``; periodic small spikes →
    ``dividend_like``; one large jump → ``split_ratio_mismatch``.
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
