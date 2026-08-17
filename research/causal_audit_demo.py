"""Diagnostic demo of `audit_causality` on real, already-shipped signal functions.

Motivated by the tier-1 scout insight arXiv:2607.04958 ("Look-Ahead-Freedom as Temporal
Non-Interference..."): a differential lookahead probe truncates a bundle's history at a
cutoff date, reruns the signal function, and diffs the output on shared dates against the
full-data run — any divergence proves the function peeked into the future.

This is NOT a gate (see `research/causal_audit.py` docstring — wiring it into
the mandatory `run_experiment` gate chain is a separate, undecided call). Here it is run
purely diagnostically against two real signal functions already in this repo, to show the
checker validates against known-good code, not just synthetic fixtures: this repo has been
disciplined about causality, so both runs are expected to PASS.

    uv run python research/causal_audit_demo.py
"""

from __future__ import annotations

# reuse the real signal functions from their own e2e scripts (research/ is not a package)
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from causal_audit import CausalAuditResult, audit_causality  # type: ignore[import-not-found]
from kama_trend_e2e import kama_trend, ma200_trend  # type: ignore[import-not-found]
from vrp_timing_e2e import _bundle as _vrp_bundle  # type: ignore[import-not-found]
from vrp_timing_e2e import vrp_positive  # type: ignore[import-not-found]

START = datetime(2004, 1, 1, tzinfo=UTC)


def _report(tag: str, res: CausalAuditResult) -> None:
    verdict = "PASS (no lookahead detected)" if res.passed else "FAIL (lookahead detected!)"
    print(f"{tag:24} {verdict}")
    print(f"{'':24} probe dates: {[str(d.date()) for d in res.probe_dates]}")
    if not res.passed:
        print(
            f"{'':24} first violation: {res.first_violation_date}  max diff: {res.max_divergence:.3e}"
        )
        print(res.violations.head(10).to_string(index=False))


def main() -> None:
    print("--- causal_audit_demo: differential lookahead probe on real signal functions ---\n")

    # 1) vrp_positive (research/vrp_timing_e2e.py) — "hold SPX while VRP > 0"
    vrp_bundle = _vrp_bundle()
    n = len(vrp_bundle["close"])
    idx = vrp_bundle["close"].index
    probes = [idx[n // 4], idx[n // 2], idx[3 * n // 4]]
    res_vrp = audit_causality(vrp_positive, vrp_bundle, probe_dates=probes)
    _report("vrp_positive", res_vrp)
    print()

    # 2) kama_trend + its ma200_trend guard baseline (research/kama_trend_e2e.py)
    kama_bundle = {"close": vrp_bundle["close"][["SPX"]]}
    n2 = len(kama_bundle["close"])
    idx2 = kama_bundle["close"].index
    probes2 = [idx2[n2 // 4], idx2[n2 // 2], idx2[3 * n2 // 4]]
    res_kama = audit_causality(kama_trend, kama_bundle, probe_dates=probes2)
    _report("kama_trend", res_kama)
    print()

    res_ma200 = audit_causality(ma200_trend, kama_bundle, probe_dates=probes2)
    _report("ma200_trend", res_ma200)
    print()

    all_passed = res_vrp.passed and res_kama.passed and res_ma200.passed
    print(
        "--- summary ---\n"
        f"all 3 real signal functions passed the causal audit: {all_passed}\n"
        "(expected — this repo already gates every experiment through "
        "quant.experiment.gates.truncation_invariance_gate; this demo validates the new "
        "diagnostic checker against known-good code, not just synthetic fixtures.)"
    )


if __name__ == "__main__":
    main()
