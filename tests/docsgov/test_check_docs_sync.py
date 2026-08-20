"""Spec for scripts/check_docs_sync.py — changelog/research-log 软提醒的纯分类逻辑。

设计取舍(同 scripts/check_strategy_ledger.py):**故意不做硬闸**。changelog/research-log
是需要人工提炼"为什么重要"的叙述性文档,不是能从 diff 机械生成的东西;这里只测两条
分类函数本身,CI 里只用来发一条提醒评论,不拦截合并。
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
    """重跑既有 family 覆盖旧 parquet 是 git 的 modify(M),不是 add(A)——不算"新方向"信号。"""
    changed = ["research/ledger/e2e_vrp_buy_hold.parquet"]
    assert classify_research_log(changed, []) is False


def test_empty_diff_does_not_flag_research_log() -> None:
    assert classify_research_log([], []) is False
