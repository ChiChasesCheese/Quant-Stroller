"""已 REJECT 的 pod 因子模块迁出 src/quant/alpha(qs-6yyk.12,收缩 epic qs-6yyk)。

证据(审计 A1,AST 入向普查):17 个模块在 ``src`` 里的唯一入边是彼此之间的互相引用;真正的
消费方只有 ``research/pods/pod*/eval.py`` 及各自的 tests —— 每一个都已在
``research/pods/BATCH_REPORT.md`` 或对应 ledger 里判过 REJECT。17 个模块 = 15 个 pod 因子家族
(``earnings_preannouncement`` 系列算三个文件)。

**2026-08-18 用户判据收窄:** 静态「零 importer」≠ 没用 —— 收缩只准删 RETIRED / OUTDATED /
DUPLICATE,不是工具箱函数。``orthogonalize.py``(``gram_schmidt_orthogonalize`` /
``symmetric_orthogonalize``,通用的信号正交化工具函数,不是某个 REJECT 因子的私有实现)因此
**留在** ``src/quant/alpha``,不随 pod 因子模块迁出 —— 尽管它当时唯一的 src 消费者
(``earnings_preannouncement_v2``)一起搬去了 research/。``research/pods/podF2_preannounce_neutral/
earnings_preannouncement_v2.py`` 照常 ``from quant.alpha.orthogonalize import
gram_schmidt_orthogonalize``(research/pods 里的模块本来就允许 import ``quant.*``)。

这是 task 票的收尾探针,不是 bug 探针:同一 PR 内先红后绿,所以**不带** xfail 标记 —— 它的角色
是永久回归守卫(有人再把这些模块加回 ``src/quant/alpha`` 会立刻红)。

阳性对照钉住的是「探针测的是这 17 个模块,不是 alpha 包整体」:``features``/``providers``/
``cn_option_variance``/``deribit_variance``/``combo``/``catalog`` 这些仍在 src 里被真消费的模块,
以及 ``orthogonalize``(留在 src 的工具箱函数,连同它在 ``alpha/__init__.py`` 里的再导出)必须
仍可 import;``python -m quant.probes`` 必须仍能跑通并且 ``test_qs_e1nu_7``(改了 import 后
仍应保持登记、仍是绿的)不受影响。
"""

from __future__ import annotations

import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path

import pytest

import quant.alpha as alpha

REPO_ROOT = Path(__file__).resolve().parents[2]

#: 17 个已 REJECT 的 pod 因子模块(``earnings_preannouncement`` 系列算三个)。``orthogonalize``
#: 不在这里 —— 它是通用工具箱函数,留在 src(2026-08-18 用户判据)。
RETIRED_MODULES = (
    "quant.alpha.cn_lockup_supply",
    "quant.alpha.cn_futures_member",
    "quant.alpha.cn_call_auction",
    "quant.alpha.earnings_preannouncement",
    "quant.alpha.earnings_preannouncement_v2",
    "quant.alpha.earnings_preannouncement_tail",
    "quant.alpha.billboard_flow",
    "quant.alpha.margin_flow",
    "quant.alpha.shareholder_count",
    "quant.alpha.index_reconstitution",
    "quant.alpha.fundamental_events",
    "quant.alpha.overnight_execution",
    "quant.alpha.net_share_issuance",
    "quant.alpha.ipo_event",
    "quant.alpha.directional_change",
    "quant.alpha.intraday",
    "quant.alpha.expiry_calendar",
)

#: 阳性对照:仍在 src 里被真消费(或本身就是核心横截面算子/大 provider/通用工具箱)的模块,
#: 必须仍然可 import。``orthogonalize`` 是本票唯一一个"曾经差点被迁走,判定该留下"的模块。
SURVIVING_MODULES = (
    "quant.alpha.features",
    "quant.alpha.providers",
    "quant.alpha.cn_option_variance",
    "quant.alpha.deribit_variance",
    "quant.alpha.combo",
    "quant.alpha.catalog",
    "quant.alpha.orthogonalize",
)

#: 每个退休模块在 ``research/pods/`` 下的新家 —— 迁移不是删除,是搬家。
NEW_HOMES = {
    "cn_lockup_supply": "research/pods/podI_lockup_supply/cn_lockup_supply.py",
    "cn_futures_member": "research/pods/podK_futures_member/cn_futures_member.py",
    "cn_call_auction": "research/pods/podJ_call_auction/cn_call_auction.py",
    "earnings_preannouncement": "research/pods/podF_preannounce_drift/earnings_preannouncement.py",
    "earnings_preannouncement_v2": (
        "research/pods/podF2_preannounce_neutral/earnings_preannouncement_v2.py"
    ),
    "earnings_preannouncement_tail": (
        "research/pods/podL_preannounce_tail/earnings_preannouncement_tail.py"
    ),
    "billboard_flow": "research/pods/podE_billboard_flow/billboard_flow.py",
    "margin_flow": "research/pods/podD_margin_flow/margin_flow.py",
    "shareholder_count": "research/pods/podG_shareholder_count/shareholder_count.py",
    "index_reconstitution": "research/pods/podB_index_recon/index_reconstitution.py",
    "fundamental_events": "research/pods/_shared/fundamental_events.py",
    "overnight_execution": "research/pods/podO_overnight_recheck/overnight_execution.py",
    "net_share_issuance": "research/pods/_shared/net_share_issuance.py",
    "ipo_event": "research/pods/_shared/ipo_event.py",
    "directional_change": "research/pods/_shared/directional_change.py",
    "intraday": "research/pods/_shared/intraday.py",
    "expiry_calendar": "research/pods/_shared/expiry_calendar.py",
}


@pytest.mark.parametrize("module", RETIRED_MODULES)
def test_retired_pod_modules_are_gone_from_alpha(module: str) -> None:
    assert find_spec(module) is None, f"{module} 应已迁出 src/quant/alpha(qs-6yyk.12)"


@pytest.mark.parametrize("module", RETIRED_MODULES)
def test_retired_pod_modules_moved_not_deleted(module: str) -> None:
    """迁移不是删除 —— 每个退休模块必须能在它新家的 research/pods/ 路径下找到。"""
    stem = module.rsplit(".", 1)[-1]
    dest = REPO_ROOT / NEW_HOMES[stem]
    assert dest.is_file(), f"{module} 应已迁到 {dest.relative_to(REPO_ROOT)}"


def test_orthogonalize_stays_in_src_and_alpha_all_positive_control() -> None:
    """阳性对照:``orthogonalize`` 是工具箱函数(不是某个 REJECT 因子的私有实现),
    2026-08-18 判据收窄后留在 src——``alpha/__init__.py`` 的再导出必须还在,证明本票没有
    误伤它。"""
    assert find_spec("quant.alpha.orthogonalize") is not None
    surviving_symbols = {"gram_schmidt_orthogonalize", "symmetric_orthogonalize"}
    assert surviving_symbols.issubset(alpha.__all__)
    assert all(hasattr(alpha, name) for name in surviving_symbols)


@pytest.mark.parametrize("module", SURVIVING_MODULES)
def test_surviving_alpha_modules_still_importable_positive_control(module: str) -> None:
    """阳性对照:同一判据施加在存活模块上必须为「在」——证明探针测的是模块,不是拼写。"""
    assert find_spec(module) is not None, f"{module} 不应受本票影响"


def test_probes_module_still_runs_and_registers_qs_e1nu_7_positive_control() -> None:
    """``python -m quant.probes`` 是这套探针机制自己的收尾闸(ADR-0012)。``test_qs_e1nu_7.py``
    的 import 在本票里改了指向(``quant.alpha.index_reconstitution`` ->
    ``research.pods.podB_index_recon.index_reconstitution``),它必须仍然是一个能跑、能被
    ``quant.probes`` 扫到的探针文件 —— 不是本票把它连带弄哑了。"""
    result = subprocess.run(
        [sys.executable, "-m", "quant.probes"],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr

    probe_file = REPO_ROOT / "tests" / "probes" / "test_qs_e1nu_7.py"
    assert probe_file.is_file(), "test_qs_e1nu_7.py 不应被本票误删"
    from research.pods.podB_index_recon.index_reconstitution import (
        membership_panel,  # noqa: F401 -- import-resolves is the assertion
    )
