"""Spec for scripts/check_docs_sync.py -- the pure classification logic of the changelog/research-
log advisory.

Design trade-off (same as scripts/check_strategy_ledger.py): **deliberately not a hard gate**.
changelog/research-log are narrative docs that need a human to distill "why it matters", not
something mechanically generated from a diff; only the two classification functions themselves
are tested here, and CI only uses them to post a reminder comment, not to block merging.
"""

from __future__ import annotations

from scripts.check_docs_sync import classify_changelog, classify_research_log


def test_capability_change_without_changelog_flags() -> None:
    changed = ["src/quant/risk/exposures.py"]
    assert classify_changelog(changed) is True


def test_capability_change_with_changelog_does_not_flag() -> None:
    changed = ["src/quant/risk/exposures.py", "docs/changelog.md"]
    assert classify_changelog(changed) is False


def test_test_only_change_does_not_flag_changelog() -> None:
    changed = ["tests/risk/test_risk_exposures.py"]
    assert classify_changelog(changed) is False


def test_docs_only_change_does_not_flag_changelog() -> None:
    changed = ["docs/deep/factor-catalog.md", "docs/deep/factor-risk-and-idiosyncratic-alpha.md"]
    assert classify_changelog(changed) is False


def test_empty_diff_does_not_flag_changelog() -> None:
    assert classify_changelog([]) is False


def test_new_ledger_file_without_research_log_flags() -> None:
    added = ["research/ledger/e2e_vrp_mh_avg.parquet"]
    assert classify_research_log(added, added) is True


def test_new_ledger_file_with_research_log_does_not_flag() -> None:
    added = ["research/ledger/e2e_vrp_mh_avg.parquet"]
    changed = [*added, "docs/research-log.md"]
    assert classify_research_log(changed, added) is False


def test_modified_not_added_ledger_file_does_not_flag() -> None:
    """Re-running an existing family and overwriting an old parquet is a git modify (M), not add (A)
    -- it does not count as a "new direction" signal."""
    changed = ["research/ledger/e2e_vrp_buy_hold.parquet"]
    assert classify_research_log(changed, []) is False


def test_empty_diff_does_not_flag_research_log() -> None:
    assert classify_research_log([], []) is False
