"""research/ 清杂的可执行验收(qs-6yyk.11,epic qs-6yyk 代码库收缩 2026-08)。

这不是 bug 票,而是一次有明确终态的清理;探针的用法因此不是 strict xfail,而是
**先红后绿**:写票时(清理前)每一条都红,PR 落地后全绿,之后作为回归守卫钉住终态——
被删的脚本不许再长回来、`research/logs/` 只许留白名单、归档目录必须完整。

审计依据 `research/meta/research_classification_20260816.csv`(每个文件的 rg -w 引用数、
sibling 产物、ledger family/exp_id 命中、判决);本票动手前又对每个删除候选重跑了一遍
`rg -w <basename>`(全仓,排除 .venv / 分类表本身)并查了 canonical ledger 与
`research/ledger_snapshot.parquet` 的 family / exp_id 字面量 —— 十个全部零命中。

阳性对照:KEEP 名单里的脚本(`gen_golden_decisions.py`、`fx_value_holdout_e2e.py`、
`counterfactual_no_gates.py`)必须仍在原位 —— 证明这里量的是「被点名删除的文件不在」,
不是「research/ 被清空了」。
"""

from __future__ import annotations

import subprocess
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
_RESEARCH = _REPO / "research"

#: 零引用 + 无 sibling 产物 + 无 ledger family/exp_id 字面量 → 删。
#: 2026-08-18 用户规则收窄:静态「零引用」≠ 未用 —— agent 常临时跑 probe 脚本、不留痕迹;
#: 只有 RETIRED / OUTDATED / DUPLICATE 才可删,单纯的可复用 probe/tool 脚本不算。
#: 因此 pm_probe_{favorite,reversal,sweep}(Polymarket 探针)与 xs_exit_overlay_probe(探针)
#: 从这份名单移出、从 origin/main 原样恢复 —— 见下方 RESTORED_PROBE_TOOLS。
DELETED_SCRIPTS = (
    "zz1000_positions.py",
    "dryrun_us_momentum.py",
    "xsource_funding_reconcile.py",
    "causal_audit_demo.py",
    "risk_gateway_demo.py",
    "scoreboard_e2e.py",
)
#: 收窄后保留的可复用 probe/tool 脚本 —— 阳性对照:必须原样在 research/ 根下(未删/未归档)。
RESTORED_PROBE_TOOLS = (
    "pm_probe_favorite.py",
    "pm_probe_reversal.py",
    "pm_probe_sweep.py",
    "xs_exit_overlay_probe.py",
)
#: alpha-jungle 中间产物(无消费者)+ 孤儿 worktree ledger 打包(10 条判决已补入主账后删)。
DELETED_DATA = (
    "aj_ensemble_zoo.json",
    "aj_mine_fsa.json",
    "aj_mine_fsa2.json",
    "aj_mine_nofsa.json",
    "aj_mine_nofsa2.json",
    "worktree_ledger_leftovers_20260704.tar.gz",
)
#: 有判决/有收据但已无活跃消费者的 e2e / probe → `research/archive/`(README 登记)。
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
#: research/logs/ 里被跟踪的**代码**(cost_profiles.csv 的出处、qs-3jxz 时间戳探针、
#: baseline 重建脚本)→ `research/probes/`;它们被 src/tests 的 docstring 引用,不可删。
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
#: 清理前 `git ls-files research/logs` 里的 21 个违规路径(代码 / 被取代的 dump / 运行日志)。
#: 断言是**否定集**:这些路径不许再被跟踪 —— 数据区随时有人直推新收据到 logs/,
#: 「等于白名单」的等式会反复红,而否定集永远稳(白名单本身归 logs/README.md 维护)。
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
#: 归到文档区:进程日志 → meta/,REJECT 判决叙事 → rejected/。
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
    assert not still, f"零引用脚本仍在: {still}"


def test_restored_probe_tools_are_present() -> None:
    """阳性对照:收窄后这四个 probe/tool 脚本必须原样在 research/ 根下(未删/未归档)。"""
    missing = [n for n in RESTORED_PROBE_TOOLS if not (_RESEARCH / n).exists()]
    assert not missing, f"应保留的 probe/tool 脚本不在: {missing}"
    archived = [n for n in RESTORED_PROBE_TOOLS if (_RESEARCH / "archive" / n).exists()]
    assert not archived, f"probe/tool 脚本不该被归档: {archived}"


def test_orphan_data_blobs_are_gone() -> None:
    still = [n for n in DELETED_DATA if (_RESEARCH / n).exists()]
    assert not still, f"孤儿数据仍在: {still}"


def test_archived_scripts_moved_not_deleted() -> None:
    archive = _RESEARCH / "archive"
    missing = [n for n in ARCHIVED if not (archive / n).exists()]
    lingering = [n for n in ARCHIVED if (_RESEARCH / n).exists()]
    assert not missing, f"未归档: {missing}"
    assert not lingering, f"归档后原位仍有副本: {lingering}"
    # 归档目录必须在 research/README.md 登记 —— 否则下一轮审计又把它当无主目录。
    assert "archive/" in (_RESEARCH / "README.md").read_text(encoding="utf-8")


def test_probe_scripts_promoted_out_of_logs() -> None:
    probes = _RESEARCH / "probes"
    missing = [n for n in PROBES if not (probes / n).exists()]
    lingering = [n for n in PROBES if (_RESEARCH / "logs" / n).exists()]
    assert not missing, f"探针脚本未上提: {missing}"
    assert not lingering, f"logs/ 里仍有探针脚本副本: {lingering}"


def test_logs_offenders_are_no_longer_tracked() -> None:
    """README 说 logs/ 不提交:清理掉的 13 个代码/日志路径不许再被 git 跟踪(否定集)。"""
    tracked = set(_tracked("research/logs"))
    back = sorted(tracked & LOGS_MUST_NOT_BE_TRACKED)
    assert not back, f"logs/ 里又被跟踪了: {back}"


def test_logs_dir_is_gitignored_by_default_positive_control() -> None:
    """阳性对照:忽略规则真的在(`research/logs/*`),而白名单外的新文件默认不进 git;
    同时被搬走的出处脚本仍在 research/probes(不是被删掉了才「不再跟踪」)。"""
    rules = (_REPO / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "research/logs/*" in rules
    assert "!research/logs/README.md" in rules
    assert all((_RESEARCH / "probes" / n).exists() for n in PROBES)


def test_stale_provenance_paths_are_rewritten() -> None:
    """引用探针脚本的 src/tests 必须指向新家 —— 出处链不能因搬家断掉。"""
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
    assert not stale, f"仍指向 research/logs/ 的旧路径: {stale}"


def test_narrative_docs_filed_in_doc_zone() -> None:
    for old, new in MOVED_DOCS.items():
        assert not (_RESEARCH / old).exists(), f"{old} 仍在 research/ 根"
        assert (_RESEARCH / new).exists(), f"{new} 不存在"


def test_keep_list_untouched_positive_control() -> None:
    """阳性对照:检测器量的是「点名的文件不在」,不是「research/ 空了」。"""
    gone = [n for n in KEEP_POSITIVE_CONTROL if not (_RESEARCH / n).exists()]
    assert not gone, f"KEEP 名单被误伤: {gone}"
    assert (_RESEARCH / "ledger_snapshot.parquet").exists()
