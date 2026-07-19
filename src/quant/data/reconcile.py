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

    def to_dict(self) -> dict[str, Any]:
        return {
            "domain": self.domain,
            "canonical": self.canonical,
            "corroborators": self.corroborators,
            "n_pairs": len(self.pairs),
            "n_flagged": len(self.flagged_symbols),
            "flagged_symbols": self.flagged_symbols,
            "canonical_suspects": self.canonical_suspects,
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
