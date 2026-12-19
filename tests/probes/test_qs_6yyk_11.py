"""Executable acceptance for the research/ cleanup (qs-6yyk.11, epic qs-6yyk codebase shrink
2026-08).

This is not a bug ticket but a cleanup with a definite end state; the probe is therefore used
not as a strict xfail but as **red first, then green**: when the ticket was written (before the
cleanup) every check was red, after the PR lands all are green, and afterwards they pin the end
state as regression guards -- deleted scripts must not grow back, `research/logs/` may hold only
the allowlist, and the archive directory must be complete.

The audit basis is `research/meta/research_classification_20260816.csv` (per file: rg -w
reference count, sibling artifacts, ledger family/exp_id hits, verdict); before acting, this
ticket reran `rg -w <basename>` for every deletion candidate (whole repo, excluding .venv and
the classification table itself) and also checked the canonical ledger and the family / exp_id
literals of `research/ledger_snapshot.parquet` -- all ten had zero hits.

Positive control: the scripts on the KEEP list (`gen_golden_decisions.py`,
`fx_value_holdout_e2e.py`, `counterfactual_no_gates.py`) must still be in place -- proving that
what is measured here is "the named deleted files are gone", not "research/ was emptied".
"""

from __future__ import annotations

import subprocess
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
_RESEARCH = _REPO / "research"

#: Zero references + no sibling artifacts + no ledger family/exp_id literals -> delete.
#: 2026-08-18 user rule narrowed: statically "zero references" != unused -- agents often run
#: probe scripts ad hoc and leave no trace; only RETIRED / OUTDATED / DUPLICATE may be deleted,
#: a merely reusable probe/tool script does not count.
#: So pm_probe_{favorite,reversal,sweep} (Polymarket probes) and xs_exit_overlay_probe (probe)
#: were moved off this list and restored verbatim from origin/main -- see
#: RESTORED_PROBE_TOOLS below.
DELETED_SCRIPTS = (
    "zz1000_positions.py",
    "dryrun_us_momentum.py",
    "xsource_funding_reconcile.py",
    "causal_audit_demo.py",
    "risk_gateway_demo.py",
    "scoreboard_e2e.py",
)
#: Reusable probe/tool scripts kept after the narrowing -- positive control: must stay as-is under
#: research/ root (not deleted/archived).
RESTORED_PROBE_TOOLS = (
    "pm_probe_favorite.py",
    "pm_probe_reversal.py",
    "pm_probe_sweep.py",
    "xs_exit_overlay_probe.py",
)
#: alpha-jungle intermediates (no consumers) + orphan worktree ledger bundle (deleted after its 10
#: verdicts were added to the main ledger).
DELETED_DATA = (
    "aj_ensemble_zoo.json",
    "aj_mine_fsa.json",
    "aj_mine_fsa2.json",
    "aj_mine_nofsa.json",
    "aj_mine_nofsa2.json",
    "worktree_ledger_leftovers_20260704.tar.gz",
)
#: e2e / probes that have a verdict/receipt but no active consumer -> `research/archive/`
#: (registered in the README).
ARCHIVED = (
    "cn_factors_refined_e2e.py",
    "cn_pead_event_e2e.py",
    "cn_pead_variants_e2e.py",
    "cn_zoo_battery_e2e.py",
    "cot_positioning_e2e.py",
    "crisis_cost_stress_e2e.py",
    "dsr_breakeven_e2e.py",
    "fx_carry_xs_e2e.py",
    "liquidity_filter_e2e.py",
    "pbo_e2e.py",
    "regime_e2e.py",
    "risk_free_e2e.py",
    "realistic_cost_demo.py",
    "f1f5_full_market_report.py",
    "qs_84th_book_drill.py",
    "data_inventory_gate_capacity.py",
    "ib_probe_round2.py",
    "ib_probe_round3_futures.py",
    "ib_probe_round3b_futures.py",
    "ib_live_node_smoke.py",
)
#: **Code** tracked in research/logs/ (provenance of cost_profiles.csv, the qs-3jxz timestamp
#: probe, the baseline rebuild script) -> `research/probes/`; they are referenced by docstrings
#: in src/tests and must not be deleted.
PROBES = (
    "adhoc_measure_ushape.py",
    "adhoc_measure_minute_spread.py",
    "adhoc_measure_crypto_cycle.py",
    "adhoc_calibrate_minute_demo.py",
    "adhoc_calibrate_minute_demo_harness.py",
    "qs-3jxz_eodhd_intraday_probe.py",
    "qs-3jxz_okx_ts_probe.py",
    "qs3qyx_rebuild_baseline.py",
)
#: The 21 violating paths in `git ls-files research/logs` before the cleanup (code / superseded
#: dumps / run logs). The assertion is a **negative set**: these paths must not be tracked
#: again -- the data zone gets new receipts pushed straight into logs/ at any time, so an
#: "equals the allowlist" equality would go red over and over, whereas a negative set is always
#: stable (the allowlist itself is maintained by logs/README.md).
LOGS_MUST_NOT_BE_TRACKED = frozenset(
    {
        *(f"research/logs/{n}" for n in PROBES),
        "research/logs/qs-3jxz_eodhd_intraday_probe.json",
        "research/logs/qs-3jxz_eodhd_intraday_probe.txt",
        "research/logs/qs-3jxz_okx_ts_probe.json",
        "research/logs/qs-3jxz_okx_ts_probe.txt",
        "research/logs/funding_archive.log",
    }
)
#: Moved to the docs zone: process logs -> meta/, REJECT verdict narratives -> rejected/.
MOVED_DOCS = {
    "freqtrade_parity_iterations.md": "meta/2026-06-freqtrade-parity-iterations.md",
    "intraday_momentum.md": "rejected/intraday_momentum.md",
}
KEEP_POSITIVE_CONTROL = (
    "gen_golden_decisions.py",
    "fx_value_holdout_e2e.py",
    "fx_value_robustness_e2e.py",
    "stress_correlation_e2e.py",
    "counterfactual_no_gates.py",
)


def _tracked(rel: str) -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", rel], cwd=_REPO, capture_output=True, text=True, check=True
    ).stdout
    return sorted(line for line in out.splitlines() if line)


def test_zero_reference_scripts_are_gone() -> None:
    still = [n for n in DELETED_SCRIPTS if (_RESEARCH / n).exists()]
    assert not still, f"zero-reference scripts still present: {still}"


def test_restored_probe_tools_are_present() -> None:
    """Positive control: after the narrowing, these four probe/tool scripts must stay as-is under
    research/ root (not deleted/archived).
    """
    missing = [n for n in RESTORED_PROBE_TOOLS if not (_RESEARCH / n).exists()]
    assert not missing, f"probe/tool scripts that should be kept are missing: {missing}"
    archived = [n for n in RESTORED_PROBE_TOOLS if (_RESEARCH / "archive" / n).exists()]
    assert not archived, f"probe/tool scripts should not be archived: {archived}"


def test_orphan_data_blobs_are_gone() -> None:
    still = [n for n in DELETED_DATA if (_RESEARCH / n).exists()]
    assert not still, f"orphan data still present: {still}"


def test_archived_scripts_moved_not_deleted() -> None:
    archive = _RESEARCH / "archive"
    missing = [n for n in ARCHIVED if not (archive / n).exists()]
    lingering = [n for n in ARCHIVED if (_RESEARCH / n).exists()]
    assert not missing, f"not archived: {missing}"
    assert not lingering, f"copy still at the original location after archiving: {lingering}"
    # The archive directory must be registered in research/README.md -- otherwise the next audit
    # treats it as an ownerless directory again.
    assert "archive/" in (_RESEARCH / "README.md").read_text(encoding="utf-8")


def test_probe_scripts_promoted_out_of_logs() -> None:
    probes = _RESEARCH / "probes"
    missing = [n for n in PROBES if not (probes / n).exists()]
    lingering = [n for n in PROBES if (_RESEARCH / "logs" / n).exists()]
    assert not missing, f"probe scripts not promoted: {missing}"
    assert not lingering, f"probe script copies still in logs/: {lingering}"


def test_logs_offenders_are_no_longer_tracked() -> None:
    """The README says logs/ is not committed: the 13 code/log paths cleaned out must not be tracked
    by git again (negative set).
    """
    tracked = set(_tracked("research/logs"))
    back = sorted(tracked & LOGS_MUST_NOT_BE_TRACKED)
    assert not back, f"tracked again in logs/: {back}"


def test_logs_dir_is_gitignored_by_default_positive_control() -> None:
    """Positive control: the ignore rule is really there (`research/logs/*`), so new files outside
    the allowlist stay out of git by default; and the relocated provenance scripts are still in
    research/probes (they are not "no longer tracked" merely because they were deleted)."""
    rules = (_REPO / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "research/logs/*" in rules
    assert "!research/logs/README.md" in rules
    assert all((_RESEARCH / "probes" / n).exists() for n in PROBES)


def test_stale_provenance_paths_are_rewritten() -> None:
    """src/tests that reference the probe scripts must point at the new home -- the provenance chain
    must not break because of the move.
    """
    referrers = (
        _REPO / "src/quant/core/cost_model.py",
        _REPO / "src/quant/data/sources/ccxt_src.py",
        _REPO / "src/quant/data/sources/eodhd_intraday_src.py",
        _REPO / "src/quant/data/quality.py",
        _REPO / "tests/backtest/test_cost_model_minute.py",
        _REPO / "tests/data/test_bar_timestamp_convention.py",
        _REPO / "tests/data/test_source_ccxt.py",
        _REPO / "tests/experiment/test_minute_cadence_gate_demo.py",
        _REPO / "research/dryrun_book_suite.py",
    )
    stale = [
        str(p.relative_to(_REPO))
        for p in referrers
        for n in PROBES
        if f"research/logs/{n}" in p.read_text(encoding="utf-8")
    ]
    assert not stale, f"still pointing at the old research/logs/ path: {stale}"


def test_narrative_docs_filed_in_doc_zone() -> None:
    for old, new in MOVED_DOCS.items():
        assert not (_RESEARCH / old).exists(), f"{old} still in research/ root"
        assert (_RESEARCH / new).exists(), f"{new} does not exist"


def test_keep_list_untouched_positive_control() -> None:
    """Positive control: the detector measures "the named files are gone", not "research/ was
    emptied".
    """
    gone = [n for n in KEEP_POSITIVE_CONTROL if not (_RESEARCH / n).exists()]
    assert not gone, f"KEEP list hit by mistake: {gone}"
    assert (_RESEARCH / "ledger_snapshot.parquet").exists()
