"""Spec for scripts/check_strategy_ledger.py — 策略改动软提醒的纯分类逻辑。

设计取舍(见脚本 docstring):这条**故意不做硬闸**——本仓库真实工作流里,写策略代码
和实跑产出 ledger 经常分属不同 PR、甚至不同主机(fornax GPU),硬性要求"同一个 PR
必须两者都有"会把这套已经在用的正常节奏判成违规。所以这里只测分类函数本身
(什么算"策略相关改动"、什么算"已有 ledger 佐证"),CI 里只用来发一条提醒评论,
不拦截合并。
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
    """catalog.py/library.py/base.py 是登记/基建代码,不是"新策略",改它们不该被提醒。"""
    changed = ["src/quant/alpha/catalog.py", "src/quant/alpha/library.py"]
    assert classify(changed) is False


def test_docs_only_change_does_not_flag() -> None:
    changed = ["docs/deep/factor-catalog.md", "research/backlog/tickets.jsonl"]
    assert classify(changed) is False


def test_nested_research_subdir_script_does_not_count() -> None:
    """约定是 research/*.py 扁平脚本才算;research/rejected/ 之类子目录下的东西不算。"""
    changed = ["research/rejected/overnight_anomaly.md"]
    assert classify(changed) is False


def test_empty_diff_does_not_flag() -> None:
    assert classify([]) is False
