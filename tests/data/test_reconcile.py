"""Cross-source reconciliation engine — the multi-vendor agreement contract (qs-m74.1).

Injects synthetic sources (no network): an agreeing corroborator reconciles clean; a
corroborator with a spinoff-style return divergence on ≥3 days is flagged; with ≥2
corroborators the engine attributes a majority-disagreement to the canonical.
"""

from __future__ import annotations

import pandas as pd
import pytest

from quant.data.health import ReconcileReport
from quant.data.quality import Severity
from quant.data.reconcile import DomainReconcileReport, PairResult, SourceRef, reconcile_domain


def _bars(returns: list[float]) -> pd.DataFrame:
    """A ts/close frame from a return path over business days (start price 100)."""
    dates = pd.bdate_range("2020-01-02", periods=len(returns) + 1, tz="UTC")
    close = [100.0]
    for r in returns:
        close.append(close[-1] * (1 + r))
    return pd.DataFrame({"ts": dates, "close": close})


# a smooth 30-day path (canonical + any faithful mirror)
_CLEAN = [0.001, -0.002, 0.003, -0.001, 0.002] * 6
# same path but 3 phantom spikes (an adjustment bug: one vendor injects returns the other lacks)
_POLLUTED = list(_CLEAN)
for _i in (5, 12, 20):
    _POLLUTED[_i] += 0.05  # +5% phantom on 3 days → cross_source_reconcile FAILs


def _fetchers(**paths: list[float]) -> dict[str, SourceRef]:
    return {
        name: SourceRef(name, (lambda p: lambda code: _bars(p))(path))
        for name, path in paths.items()
    }


def test_agreeing_corroborator_reconciles_clean() -> None:
    srcs = _fetchers(canon=_CLEAN, mirror=_CLEAN)
    rep = reconcile_domain("test", srcs["canon"], [srcs["mirror"]], ["AAA"])
    assert len(rep.pairs) == 1
    assert rep.pairs[0].report.verdict is Severity.OK
    assert rep.flagged_symbols == []


def test_divergent_corroborator_is_flagged() -> None:
    srcs = _fetchers(canon=_CLEAN, bad=_POLLUTED)
    rep = reconcile_domain("test", srcs["canon"], [srcs["bad"]], ["AAA"])
    assert rep.pairs[0].failed  # 3 phantom days → FAIL
    assert rep.flagged_symbols == ["AAA"]
    assert rep.canonical_suspects == []  # only 1 corroborator → can't attribute to canonical


def test_majority_disagreement_attributes_to_canonical() -> None:
    # canonical disagrees with BOTH corroborators (they agree with each other) → canonical suspect
    srcs = _fetchers(canon=_POLLUTED, a=_CLEAN, b=_CLEAN)
    rep = reconcile_domain("test", srcs["canon"], [srcs["a"], srcs["b"]], ["AAA"])
    assert rep.flagged_symbols == ["AAA"]
    assert rep.canonical_suspects == ["AAA"]  # 2/2 corroborators disagree → canonical is suspect


def test_single_corroborator_disagreement_not_canonical_suspect() -> None:
    # canonical agrees with one corroborator, disagrees with the other → the odd one out is
    # suspect, NOT the canonical (1 of 2 < majority)
    srcs = _fetchers(canon=_CLEAN, good=_CLEAN, bad=_POLLUTED)
    rep = reconcile_domain("test", srcs["canon"], [srcs["good"], srcs["bad"]], ["AAA"])
    assert "AAA" in rep.flagged_symbols
    assert rep.canonical_suspects == []


def test_fetch_error_and_empty_are_skipped_not_fatal() -> None:
    def boom(code: str) -> pd.DataFrame:
        raise RuntimeError("source outage")

    def empty(code: str) -> pd.DataFrame:
        return pd.DataFrame(columns=["ts", "close"])

    canon = SourceRef("canon", lambda code: _bars(_CLEAN))
    rep = reconcile_domain(
        "test", canon, [SourceRef("boom", boom), SourceRef("empty", empty)], ["AAA"]
    )
    assert rep.pairs == []  # both corroborators unusable → no pairs, no crash
    assert rep.flagged_symbols == []


# canonical_suspects_severe operates purely on ReconcileReport.correlation/max_abs_diff, so
# it's exercised directly against synthetic reports (real NVDA/MO magnitudes only make sense
# against realistic daily-return volatility, which a tiny toy return path can't reproduce).
def _report(verdict: Severity, correlation: float, max_abs_diff: float) -> ReconcileReport:
    return ReconcileReport(
        verdict=verdict,
        message="synthetic",
        n_overlap=100,
        start=None,
        end=None,
        correlation=correlation,
        max_abs_diff=max_abs_diff,
        n_divergent=5,
        divergent_dates=[],
        threshold=0.002,
    )


def _domain(pairs: list[PairResult]) -> DomainReconcileReport:
    return DomainReconcileReport("test", "canon", ["a", "b"], pairs)


def test_canonical_suspects_severe_excludes_small_magnitude_noise() -> None:
    # NVDA-class (qs-thq): both corroborators FAIL, but tightly correlated (≥0.9997) and
    # small-magnitude (≤0.9%) — the plain majority vote still flags it, severe does not.
    pairs = [
        PairResult("AAA", "a", _report(Severity.FAIL, 0.9998, 0.0035)),
        PairResult("AAA", "b", _report(Severity.FAIL, 0.9997, 0.0089)),
    ]
    rep = _domain(pairs)
    assert rep.canonical_suspects == ["AAA"]  # plain majority vote still flags it
    assert rep.canonical_suspects_severe() == []  # but it isn't a genuine adjustment bug


def test_canonical_suspects_severe_includes_spinoff_class_divergence() -> None:
    # MO-class: correlation craters (~0.60) and max|Δret| is an order of magnitude larger.
    pairs = [
        PairResult("AAA", "a", _report(Severity.FAIL, 0.60, 0.20)),
        PairResult("AAA", "b", _report(Severity.FAIL, 0.62, 0.18)),
    ]
    rep = _domain(pairs)
    assert rep.canonical_suspects == ["AAA"]
    assert rep.canonical_suspects_severe() == ["AAA"]  # genuine bug — still caught


def test_report_serializes() -> None:
    srcs = _fetchers(canon=_CLEAN, bad=_POLLUTED)
    d = reconcile_domain("us_eod", srcs["canon"], [srcs["bad"]], ["AAA"]).to_dict()
    assert d["domain"] == "us_eod" and d["canonical"] == "canon"
    assert d["n_flagged"] == 1 and d["pairs"][0]["symbol"] == "AAA"
    with pytest.raises(KeyError):
        _ = d["nonexistent_key"]
