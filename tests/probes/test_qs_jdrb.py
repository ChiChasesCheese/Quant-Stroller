"""回撤条款是空操作:`max_dd <= 0.30` 比的是一个恒为负的数(qs-jdrb)。

`compute_metrics` 存的是**带符号的谷底**,不是幅度 —— `metrics.py:93` 写
`max_dd = float(dd.min())`,而 `dd = equity / equity.cummax() - 1` 逐点 ≤ 0。于是
`r["max_dd"] <= 0.30` 对**任何可能的存值**都为真:一次 -95% 的回撤和一次 -1% 的回撤在这道闸
下没有区别。podA:291 / podD:475 / podE:331 / podG:312 的 (I).1 判据都是这个裸比较,回撤条款
从落地起就没有拒绝过任何东西。podF:320 修过一次并留了注释(`# max_drawdown is stored
negative`),但没有回灌给兄弟 pod;podF2:514 / podI:734 / podJ:824 / podC:420 用 abs 正确。

**为什么不 import 这些 eval.py**:它们顶层拉整条研究依赖链(`quant.data.options` /
`quant.experiment.harness` / scipy),冷 import 二十秒,而被测的只是一个纯字典函数。这里用
`ast` 把 `_self_judge` 从源码里**摘出来单独编译**,喂一个手搓的臂 —— 毫秒级、离线、不碰 fornax。

**判据是行为,不是语法。**「比较式左边套没套 abs」只是当前这个缺陷的形状;真正要断言的是
**条款对负值有约束力** —— 存在一个可达的存值让它为假。所以探针直接问:「一个 -50% 回撤的臂,
(I).1 认不认?」认 = 条款不生效。这条判据顺带接受任何语义正确的写法(`abs(dd) <= 0.30`、
`dd >= -0.30`、先取幅度再存),而语法判据会把后两种误判成没修。
"""

from __future__ import annotations

import ast
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from quant.backtest.metrics import compute_metrics

_PODS = Path("research/pods")

#: 回撤条款**没有** abs 的四个 pod —— 本票的主张。
_BARE = ("podA_cn_vrp", "podD_margin_flow", "podE_billboard_flow", "podG_shareholder_count")
#: 回撤条款**已有** abs 的两个 pod —— 阳性对照(证明这套装置认得出"条款生效"的样子)。
_GUARDED = ("podF_preannounce_drift", "podI_lockup_supply")

#: 一次毁掉账户的回撤。远在 0.30 的闸之外 —— 任何生效的条款都必须拒绝它。
_RUINOUS_DD = -0.50
#: 一次闸内的回撤。每个臂在这个值上都必须过 (I).1 —— 这是"其余条款都已满足"的证据。
_SURVIVABLE_DD = -0.05


# ------------------------------------------------------------------------------- 摘判据函数 ----
def _judge_ast(pod: str) -> tuple[str, ast.FunctionDef]:
    """(pod 的 eval.py 源码, 它的 `_self_judge` 定义)。"""
    src = (_PODS / pod / "eval.py").read_text(encoding="utf-8")
    (fn,) = [
        n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "_self_judge"
    ]
    return src, fn


def _judge(pod: str) -> Callable[[dict[str, Any]], dict[str, Any]]:
    """把 `_self_judge` 单独编译成一个可调用对象 —— 不 import 它所在的模块。

    判据函数只依赖 `np` 和内建;`from __future__ import annotations` 让签名里的注解不被求值,
    于是 `typing.Any` 也不必进命名空间。
    """
    src, fn = _judge_ast(pod)
    segment = ast.get_source_segment(src, fn)
    assert segment is not None, f"{pod}: 取不到 _self_judge 的源码段"
    namespace: dict[str, Any] = {"np": np}
    # 编译的是本仓已提交的源码段,不是外部输入。
    exec(
        compile("from __future__ import annotations\n" + segment, f"<{pod}:_self_judge>", "exec"),
        namespace,
    )
    return namespace["_self_judge"]  # type: ignore[no-any-return]


# ------------------------------------------------------------------------------------- 臂 ------
# 每个臂都构造成:除回撤外,(I).1 的每一条都满足;(I).2 刻意不满足(corr ≈ 1),这样 I1 位
# 的真假只由回撤条款决定。下面 `_SURVIVABLE_DD` 的阳性对照就是在钉这一点。
def _arm_pod_a(dd: float) -> dict[str, Any]:
    return {
        "headline_sharpe_5fold_oos": 1.5,
        "worst_fold_sharpe": 0.5,
        "corr_vs_buyhold": 0.95,
        "cost_2x_sharpe": 0.5,
        "regime_sharpe": {},
        "max_dd": dd,
    }


def _arm_pod_d(dd: float) -> dict[str, Any]:
    return {
        "residual_long_sharpe_5fold_oos": 1.5,
        "worst_fold_sharpe": 0.5,
        "corr_vs_market": 0.95,
        "rank_ic_residual": {"mean_ic": 0.05},
        "research_ls_sharpe_5fold_oos": 1.0,
        "residual_minus_naked": 0.4,
        "cost_2x_sharpe": 0.5,
        "regime_sharpe": {},
        "max_dd": dd,
    }


def _arm_pod_e(dd: float) -> dict[str, Any]:
    return {
        "headline_sharpe_5fold_oos": 1.5,
        "worst_fold_sharpe": 0.5,
        "corr_vs_benchmark": 0.95,
        "param_dispersion_frac": 0.10,
        "cost_2x_sharpe": 0.5,
        "regime_sharpe": {},
        "max_dd": dd,
    }


def _arm_pod_g(dd: float) -> dict[str, Any]:
    return {
        "headline_sharpe_5fold_oos": 1.5,
        "worst_fold_sharpe": 0.5,
        "corr_vs_beta": 0.95,
        "frac_max_rel_dev": 0.10,
        "cost_2x_sharpe": 0.5,
        "regime_sharpe": {},
        "max_dd": dd,
    }


def _arm_pod_f(dd: float) -> dict[str, Any]:
    return {
        "headline_sharpe_5fold_oos": 1.5,
        "worst_fold_sharpe": 0.5,
        "corr_vs_ew_basket": 0.95,
        "param_stability_best_vs_worst": [1.0, 0.9],
        "cost_2x_sharpe": 0.5,
        "regime_sharpe": {},
        "max_dd": dd,
    }


def _arm_pod_i(dd: float) -> dict[str, Any]:
    """podI 判据吃的是整棵结果树(它自己挑最好的可部署臂),所以这里给一棵最小的。"""
    return {
        "universes": [
            {
                "universe": "zz1000",
                "dose_response_veto": {"monotone_as_expected": True},
                "arms": [
                    {
                        "name": "headline",
                        "deployable": True,
                        "excess_over_ew_sharpe": 1.5,
                        "excess_worst_fold": 0.5,
                        "param_stability_best_vs_worst": [1.0, 0.9],
                        "sharpe_2x_cost": 0.5,
                        "corr_excess_vs_ew": 0.95,
                        "max_dd": dd,
                    }
                ],
            }
        ]
    }


_ARM: dict[str, Callable[[float], dict[str, Any]]] = {
    "podA_cn_vrp": _arm_pod_a,
    "podD_margin_flow": _arm_pod_d,
    "podE_billboard_flow": _arm_pod_e,
    "podG_shareholder_count": _arm_pod_g,
    "podF_preannounce_drift": _arm_pod_f,
    "podI_lockup_supply": _arm_pod_i,
}


def _i1(pod: str, max_dd: float) -> bool:
    """跑 pod 的判据函数,取出 (I).1 那一位(各 pod 的键名不同:I1_alpha / I1_independent_alpha)。"""
    verdict = _judge(pod)(_ARM[pod](max_dd))
    (key,) = [k for k in verdict if k.startswith("I1")]
    return bool(verdict[key])


# ------------------------------------------------------------------------------- 主张(四条)----
@pytest.mark.xfail(
    strict=True, reason="qs-jdrb: podA:291 `r['max_dd'] <= 0.30` 无 abs,对恒负的存值永真"
)
def test_pod_a_refuses_a_ruinous_drawdown() -> None:
    assert _i1("podA_cn_vrp", _RUINOUS_DD) is False


@pytest.mark.xfail(
    strict=True, reason="qs-jdrb: podD:475 `r['max_dd'] <= 0.30` 无 abs,对恒负的存值永真"
)
def test_pod_d_refuses_a_ruinous_drawdown() -> None:
    assert _i1("podD_margin_flow", _RUINOUS_DD) is False


@pytest.mark.xfail(strict=True, reason="qs-jdrb: podE:331 `dd <= 0.30` 无 abs,对恒负的存值永真")
def test_pod_e_refuses_a_ruinous_drawdown() -> None:
    assert _i1("podE_billboard_flow", _RUINOUS_DD) is False


@pytest.mark.xfail(
    strict=True, reason="qs-jdrb: podG:312 `r['max_dd'] <= 0.30` 无 abs,对恒负的存值永真"
)
def test_pod_g_refuses_a_ruinous_drawdown() -> None:
    assert _i1("podG_shareholder_count", _RUINOUS_DD) is False


# ----------------------------------------------------------------------------------- 阳性对照 --
@pytest.mark.parametrize("pod", _GUARDED)
def test_a_guarded_judge_does_refuse_it_positive_control(pod: str) -> None:
    """探测器真的会响:同样一个 -50% 的臂,喂给**已经取幅度**的 podF / podI 判据必须被拒。

    没有这一条,上面四条红只能说明"某个判据说了 False",而说不清那是不是回撤条款说的。
    """
    assert _i1(pod, _RUINOUS_DD) is False


@pytest.mark.parametrize("pod", _BARE + _GUARDED)
def test_every_arm_clears_every_other_clause_positive_control(pod: str) -> None:
    """第二个对照,也是最要紧的一个:把回撤换成闸内的 -5%,**六个判据全部给 I1 = True**。

    这钉住了归因 —— 每个臂的 Sharpe / worst-fold / 参数稳定性都已经过关,于是 I1 变 False
    只可能是回撤条款说的。修好之后这条仍然绿(abs(-0.05) = 0.05 ≤ 0.30),它不是待摘的标记。
    """
    assert _i1(pod, _SURVIVABLE_DD) is True


def test_the_stored_drawdown_is_a_signed_trough_positive_control() -> None:
    """第三个对照,钉住前提:存进 `max_dd` 的是带符号的谷底,不是幅度。

    最后一行是这张票的全部内容 —— 一次 -50% 的回撤在裸条款下**照样过闸**。
    """
    equity = pd.Series([1.0, 2.0, 1.0, 1.5])  # 峰值 2.0 -> 谷底 1.0

    result = compute_metrics(equity)

    assert result.max_drawdown == pytest.approx(-0.50)
    assert result.max_drawdown <= 0.30  # 裸比较:一次腰斩照样"通过"回撤闸


def _drawdown_clauses(pod: str) -> list[ast.Compare]:
    """判据函数里"拿 max_dd 跟 0.30 比"的那些式子(顺着函数内的局部赋值展开别名)。"""
    _, fn = _judge_ast(pod)
    aliases = {
        target.id: node.value
        for node in ast.walk(fn)
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    out: list[ast.Compare] = []
    for node in ast.walk(fn):
        if not isinstance(node, ast.Compare) or len(node.comparators) != 1:
            continue
        rhs = node.comparators[0]
        if not (isinstance(rhs, ast.Constant) and rhs.value == 0.30):
            continue
        if _reads_max_dd(node.left, aliases):
            out.append(node)
    return out


def _reads_max_dd(expr: ast.expr, aliases: dict[str, ast.expr]) -> bool:
    """这个式子(展开局部别名后)最终是不是在读 `max_dd`。"""
    todo, seen = [expr], set()
    while todo:
        for node in ast.walk(todo.pop()):
            if isinstance(node, ast.Constant) and node.value == "max_dd":
                return True
            if isinstance(node, ast.Name) and node.id in aliases and node.id not in seen:
                seen.add(node.id)
                todo.append(aliases[node.id])
    return False


@pytest.mark.parametrize("pod", _BARE + _GUARDED)
def test_each_judge_has_exactly_one_drawdown_clause_positive_control(pod: str) -> None:
    """第四个对照,钉住定位:每个判据里"拿回撤跟 0.30 比"的式子有且只有一处。

    有它,行为探针指的才是一条能被找到、能被改的具体条款,而不是一团弥散的"判据行为"。
    它对修复不敏感 —— 补 abs 不会改变这个计数 —— 所以修完仍然绿。
    """
    assert len(_drawdown_clauses(pod)) == 1
