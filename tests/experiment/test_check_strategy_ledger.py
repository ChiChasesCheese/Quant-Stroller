"""Spec for scripts/check_strategy_ledger.py -- the pure classification logic of the strategy-change
advisory.

Design trade-off (see the script docstring): this **deliberately is not a hard gate** -- in this
repo's real workflow, writing strategy code and actually running it to produce a ledger often
land in different PRs, even on different hosts (fornax GPU), and strictly requiring "both in the
same PR" would classify this already-in-use normal rhythm as a violation. So only the
classification functions are tested here (what counts as a "strategy-related change", what
counts as "ledger evidence already present"); CI only uses them to post a reminder comment and
does not block merging.
"""

from __future__ import annotations

from scripts.check_strategy_ledger import classify


def test_new_strategy_file_without_ledger_flags() -> None:
    changed = ["src/quant/strategy/overnight_anomaly.py", "tests/alpha/test_overnight_anomaly.py"]
    assert classify(changed) is True


def test_new_alpha_formula_file_without_ledger_flags() -> None:
    changed = ["src/quant/alpha/alpha101.py"]
    assert classify(changed) is True


def test_new_research_script_without_ledger_flags() -> None:
    changed = ["research/library_battery.py"]
    assert classify(changed) is True


def test_strategy_change_with_ledger_row_does_not_flag() -> None:
    changed = [
        "src/quant/strategy/overnight_anomaly.py",
        "research/ledger/overnight_anom_ts_etf_w20_c5.parquet",
    ]
    assert classify(changed) is False


def test_infra_only_alpha_files_do_not_flag() -> None:
    """catalog.py/library.py/base.py are registration/infrastructure code, not a "new strategy";
    changing them should not trigger the reminder."""
    changed = ["src/quant/alpha/catalog.py", "src/quant/alpha/library.py"]
    assert classify(changed) is False


def test_docs_only_change_does_not_flag() -> None:
    changed = ["docs/deep/factor-catalog.md", "research/backlog/tickets.jsonl"]
    assert classify(changed) is False


def test_nested_research_subdir_script_does_not_count() -> None:
    """By convention only flat research/*.py scripts count; things under subdirectories such as
    research/rejected/ do not."""
    changed = ["research/rejected/overnight_anomaly.md"]
    assert classify(changed) is False


def test_empty_diff_does_not_flag() -> None:
    assert classify([]) is False
