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

The one-off adjustment-divergence diagnostics that used to live here (``diagnose_adj_divergence``
/ ``check_split_boundary`` / ``ohlc_close_adj_consistency``, qs-thq) moved to
``research/adj_diagnostics.py`` at qs-6yyk.22 — zero ``src/`` consumers, only the
NVDA investigation script used them.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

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
    ticker in the same shape the warehouse monitor's cross-validation section renders, plus the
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
