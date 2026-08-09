"""同一个量被推导十一次,五次推出了不同的数(qs-shaj)。

`run_experiment` 用 ``embargo = max(lookback, holding)``(`harness.py`)切 purged/embargo 折。
但结果里从来没有携带折边界,于是每个想出 per-fold / worst-fold 报告的 pod 都**自己再切一遍**
——再切就得**再推一次 embargo**,而那是手写在各调用点上的。十一个重切 pod,五个推出了不同的数:

| pod | 本地 embargo | harness 实际用的 |
|---|---|---|
| podD | `max(max(RET_WINDOWS), HOLDING)` = 60 | `max(5, 20)` = 20 |
| podE | `max(HOLD_DAYS, 20)` = 20 | `max(5, 5)` = 5 |
| podF | `max(LOOKBACK, HOLDING, STALE_DAYS // 3)` = 30 | `max(1, 20)` = 20 |
| podF2 | 同 podF = 30 | 20 |
| podL | 同 podF = 30 | 20 |

**这个分歧意味着什么(实测,不是推理)。**`purged_embargo_split` 的 embargo 只作用于 train 一侧,
test 折的位置只由 `n_folds` 与索引长度决定;而**冻结路径**(`reestimate="none"`,这十一个 pod 全在
上面)的 `VectorEngine.oos_returns` **根本不消费 train** ——它把信号算在 `bundle.loc[:test.max()]`
上。800 根面板实测:embargo 5/20/60/90 的 OOS 序列逐字节相同,lookback 5/20/60 的 Sharpe、逐折
Sharpe、spans 全部相同。所以错位是**标签错了,不是 purge 漏了**——五个 pod 今天报出的 per-fold
数字与 harness 的相等。**它仍然会咬人的两条通道**:

1. **丢折**:embargo 变大会掏空前几折的 train,`purged_embargo_split` 直接把它们丢掉。120 根索引
   实测:embargo 5 → 5 折、60 → 4 折、90 → 2 折。按 60 重切、而 harness 按 20 切的 pod,报出的
   逐折清单与其收益真正来自的那组折**不再一一对应**。
2. **walk-forward 路径**:`reestimate != "none"` 时 `reestimate_oos_returns` 确实在 train 上
   `select_params` 拟合,那里的 embargo 是真 purge,推错就是真漏。这些 pod 今天不在这条路上——
   但只差一个 `reestimate=` 参数。

所以缺陷是**漂移隐患本身**:一个量、十一处推导、五处已经不一致,而它喂的是 ``worst_fold >= 0``
这条 PASS 硬条款。(本 docstring 的前一版声称 harness 侧「欠 embargo / train 尾部与特征窗重叠」
—— 那是错的,冻结路径压根不在 train 上拟合,已按实测撤回。podD 申报 `lookback=5` 而残差化真的
回看 60 日,是 **ledger 行里的失实披露**,并且会在改用 `reestimate` 的那天变成真漏,不是今天的
数值错误。)本探针只记录,不修改任何 pod。

**探针不 import pod**:每个 `eval.py` 顶层就 import fornax 侧依赖(`CN_DATASET` 路径、
jqdata 面板),本机 import 必炸。改用 `ast` 读源文件——常量都是模块级 int/元组字面量,
embargo 都是单条 `embargo = max(...)`,一个只认字面量/名字/`max`/`min`/四则的小求值器就够,
而且它读的正是**将来会被改掉的那几行**。
"""

from __future__ import annotations

import ast
import operator
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

_REPO = Path(__file__).resolve().parents[2]
_PODS = _REPO / "research" / "pods"


@dataclass(frozen=True)
class PodSpec:
    """一个重切 pod:它向 `run_experiment` 申报的 lookback/holding **表达式原样**。

    存表达式而不是数值,是为了让下面的阳性对照能把这张表和源码对上——一张手抄的数值表
    在 pod 改了常量之后会静默地开始量别的东西(qs-ge8a 的教训)。
    """

    pod: str
    lookback: str
    holding: str
    #: 调用点的**形参名 → 代表性实参常量名**。只有 podK 需要:它的 embargo 写作
    #: `max(lookback, holding)`,而 `lookback`/`holding` 正是它转发给 `run_experiment` 的同两个
    #: 形参(`eval.py:625` 与 `:636-637`),所以两边恒等——把形参绑到某一条 arm 的实参上,
    #: 只是让同一条断言能统一跑,并不改变结论。绑定的正确性由下面的结构性阳性对照单独钉住。
    bind: Mapping[str, str] = field(default_factory=dict)


#: 十一个在 `eval.py` 里自己重切 purged/embargo 折的 pod(podB/podC/podO 不在本票范围)。
_SPECS: tuple[PodSpec, ...] = (
    PodSpec("podA_cn_vrp", "VOL_LB", "HOLDING"),
    PodSpec("podD_margin_flow", "LOOKBACK", "HOLDING"),
    PodSpec("podE_billboard_flow", "HOLD_DAYS", "HOLD_DAYS"),
    PodSpec("podF_preannounce_drift", "LOOKBACK", "HOLDING"),
    PodSpec("podF2_preannounce_neutral", "LOOKBACK", "HOLDING"),
    PodSpec("podG_shareholder_count", "RET_LB", "HOLDING"),
    PodSpec("podH_cn_option_varharvest", "LOOKBACK", "HOLDING"),
    PodSpec("podI_lockup_supply", "LOOKBACK", "HOLDING"),
    PodSpec("podJ_call_auction", "LOOKBACK", "HEADLINE_HOLD"),
    PodSpec(
        "podK_futures_member",
        "lookback",
        "holding",
        {"lookback": "ZS_WINDOW", "holding": "HOLDING_MEMBER"},
    ),
    PodSpec("podL_preannounce_tail", "LOOKBACK", "HOLDING"),
)

_BY_POD = {s.pod: s for s in _SPECS}

#: 几何一致的 pod —— 本探针的「闸能变绿」侧。没有它,五条红只说明"某个数不等于另一个数",
#: 而那也可能是提取器本身在乱答。
_CONSISTENT = (
    "podA_cn_vrp",
    "podG_shareholder_count",
    "podH_cn_option_varharvest",
    "podI_lockup_supply",
    "podJ_call_auction",
    "podK_futures_member",
)

_MISALIGNED = (
    "podD_margin_flow",
    "podE_billboard_flow",
    "podF_preannounce_drift",
    "podF2_preannounce_neutral",
    "podL_preannounce_tail",
)


# ------------------------------------------------------------------- 一个只认常量的小求值器 --
class UnresolvableError(Exception):
    """表达式里有本求值器不认的东西 —— 宁可炸,也不要猜一个数出来。"""


_BINOPS: dict[type[ast.operator], Any] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.FloorDiv: operator.floordiv,
}


def _value(node: ast.AST, env: Mapping[str, Any]) -> Any:
    """字面量 / 名字 / `max`·`min` / 四则 —— pod 里 embargo 与申报值用到的全部形状。"""
    if isinstance(node, ast.Constant) and isinstance(node.value, int):
        return node.value
    if isinstance(node, ast.Name):
        if node.id not in env:
            raise UnresolvableError(node.id)
        return env[node.id]
    if isinstance(node, ast.BinOp) and type(node.op) in _BINOPS:
        return _BINOPS[type(node.op)](_value(node.left, env), _value(node.right, env))
    if isinstance(node, ast.Tuple | ast.List):
        return tuple(_value(e, env) for e in node.elts)
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in ("max", "min")
        and node.args
    ):
        fn = max if node.func.id == "max" else min
        vals = [_value(a, env) for a in node.args]
        if len(vals) == 1 and isinstance(vals[0], tuple):
            return fn(vals[0])
        return fn(vals)
    raise UnresolvableError(ast.unparse(node))


def _module_consts(tree: ast.Module) -> dict[str, Any]:
    """模块级 `NAME = <常量表达式>`,按出现顺序求值(`LOOKBACK = VOL_WINDOW + 1` 要靠这个)。"""
    env: dict[str, Any] = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if not isinstance(target, ast.Name):
            continue
        try:
            env[target.id] = _value(node.value, env)
        except UnresolvableError:
            continue  # pod 里绝大多数模块级赋值不是整数常量,跳过即可
    return env


def _embargo_assignments(tree: ast.Module) -> list[ast.expr]:
    """所有 `embargo = ...` 赋值的右值。多于一条就不该由探针替谁挑一条。"""
    out: list[ast.expr] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "embargo" for t in node.targets
        ):
            out.append(node.value)
    return out


def _declared_pairs(tree: ast.Module) -> set[tuple[str, str]]:
    """每个 `run_experiment(...)` 调用点上 `lookback=` / `holding=` 的表达式原文。"""
    pairs: set[tuple[str, str]] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        name = fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", "")
        if name != "run_experiment":
            continue
        kw = {k.arg: k.value for k in node.keywords if k.arg}
        if "lookback" in kw and "holding" in kw:
            pairs.add((ast.unparse(kw["lookback"]), ast.unparse(kw["holding"])))
    return pairs


# --------------------------------------------------------------------------- 一个 pod 的两把尺 --
@dataclass(frozen=True)
class PodCut:
    pod: str
    declared_lookback: int
    declared_holding: int
    local_embargo: int
    expr: str

    @property
    def harness_embargo(self) -> int:
        """`run_experiment` 实际用的净化间隔 —— `harness.py` 里的 `max(lookback, holding)`。"""
        return max(self.declared_lookback, self.declared_holding)


def _tree(pod: str) -> ast.Module:
    return ast.parse((_PODS / pod / "eval.py").read_text(encoding="utf-8"))


def _pod_cut(pod: str) -> PodCut:
    spec = _BY_POD[pod]
    tree = _tree(pod)
    env = dict(_module_consts(tree))
    env.update({param: env[const] for param, const in spec.bind.items()})
    (embargo_expr,) = _embargo_assignments(tree)  # 恰好一条,否则这里就该炸
    return PodCut(
        pod=pod,
        declared_lookback=int(_value(ast.parse(spec.lookback, mode="eval").body, env)),
        declared_holding=int(_value(ast.parse(spec.holding, mode="eval").body, env)),
        local_embargo=int(_value(embargo_expr, env)),
        expr=ast.unparse(embargo_expr),
    )


# ------------------------------------------------------------------------------ 五条缺陷主张 --
@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="qs-shaj: podD 本地重切 max(max(RET_WINDOWS), HOLDING)=60,harness 只拿到 max(5, 20)=20",
)
def test_pod_d_recuts_on_the_harness_fold_geometry() -> None:
    cut = _pod_cut("podD_margin_flow")
    assert cut.local_embargo == cut.harness_embargo


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="qs-shaj: podE 本地重切 max(HOLD_DAYS, 20)=20,harness 只拿到 max(5, 5)=5",
)
def test_pod_e_recuts_on_the_harness_fold_geometry() -> None:
    cut = _pod_cut("podE_billboard_flow")
    assert cut.local_embargo == cut.harness_embargo


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="qs-shaj: podF 本地重切 max(LOOKBACK, HOLDING, STALE_DAYS//3)=30,harness 拿到 20",
)
def test_pod_f_recuts_on_the_harness_fold_geometry() -> None:
    cut = _pod_cut("podF_preannounce_drift")
    assert cut.local_embargo == cut.harness_embargo


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="qs-shaj: podF2 沿用 podF 的 max(LOOKBACK, HOLDING, STALE_DAYS//3)=30,harness 拿到 20",
)
def test_pod_f2_recuts_on_the_harness_fold_geometry() -> None:
    cut = _pod_cut("podF2_preannounce_neutral")
    assert cut.local_embargo == cut.harness_embargo


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="qs-shaj: podL 沿用 podF 的 max(LOOKBACK, HOLDING, STALE_DAYS//3)=30,harness 拿到 20",
)
def test_pod_l_recuts_on_the_harness_fold_geometry() -> None:
    cut = _pod_cut("podL_preannounce_tail")
    assert cut.local_embargo == cut.harness_embargo


# --------------------------------------------------------------------------------- 阳性对照 --
@pytest.mark.parametrize("pod", _CONSISTENT)
def test_the_already_aligned_pods_stay_green_positive_control(pod: str) -> None:
    """闸能变绿:六个 pod 的两把尺本来就一样,断言在它们身上必须成立。

    没有这一侧,上面五条红只能说明"两个数不相等",而那在一个坏掉的提取器上也会成立。
    """
    cut = _pod_cut(pod)

    assert cut.local_embargo == cut.harness_embargo


@pytest.mark.parametrize("spec", _SPECS, ids=lambda s: s.pod)
def test_the_declared_table_matches_the_call_site_positive_control(spec: PodSpec) -> None:
    """这张表不是手抄的数值,而是**源码里 `run_experiment(lookback=…, holding=…)` 的原文**。

    qs-ge8a 的失败模式正是"探针看起来正常,其实一直在量别的东西":一张写死的数值表在 pod
    改了常量之后不会报错,只会静静地开始量历史。
    """
    assert (spec.lookback, spec.holding) in _declared_pairs(_tree(spec.pod))


def test_pod_k_reuses_the_very_parameters_it_forwards_positive_control() -> None:
    """podK 的一致性是**结构性**的,不是我把形参绑对了才成立的。

    它的 `embargo = max(lookback, holding)` 用的就是同一个函数转发给 `run_experiment` 的两个
    形参,所以无论哪条 arm 传什么值都恒等 —— 这条把那个结构钉住,免得上面 `bind` 的存在被
    误读成"探针替 podK 编了两个数"。
    """
    tree = _tree("podK_futures_member")
    (embargo_expr,) = _embargo_assignments(tree)

    assert ast.unparse(embargo_expr) == "max(lookback, holding)"
    assert ("lookback", "holding") in _declared_pairs(tree)


@pytest.mark.parametrize(
    ("pod", "local", "harness", "expr"),
    [
        ("podD_margin_flow", 60, 20, "max(max(RET_WINDOWS), HOLDING)"),
        ("podE_billboard_flow", 20, 5, "max(HOLD_DAYS, 20)"),
        ("podF_preannounce_drift", 30, 20, "max(LOOKBACK, HOLDING, STALE_DAYS // 3)"),
        ("podF2_preannounce_neutral", 30, 20, "max(LOOKBACK, HOLDING, STALE_DAYS // 3)"),
        ("podL_preannounce_tail", 30, 20, "max(LOOKBACK, HOLDING, STALE_DAYS // 3)"),
    ],
)
def test_the_misalignment_magnitudes_are_on_record_positive_control(
    pod: str, local: int, harness: int, expr: str
) -> None:
    """提取器**真的会响**:给它已知错位的 pod,它报出的必须是这两个具体的数和那一行原文。

    只断言"不相等"是不够的 —— 一个把两边读成 0 和 1 的提取器也满足它。数值落到记录里,
    后续票改 podD/podE 的 lookback 申报时就有 old-vs-new 的锚;表达式原文一起落,是因为
    改动会发生在**那一行**上,而一条只认数字的记录说不清改的是哪一行。
    """
    cut = _pod_cut(pod)

    assert (cut.local_embargo, cut.harness_embargo, cut.expr) == (local, harness, expr)


def test_every_recutting_pod_is_covered_positive_control() -> None:
    """十一个 pod,一个不少 —— 表缩水会让本探针悄悄放过某个 pod。"""
    assert set(_BY_POD) == set(_CONSISTENT) | set(_MISALIGNED)
    assert len(_SPECS) == 11
    for spec in _SPECS:
        assert (_PODS / spec.pod / "eval.py").is_file()


def test_the_evaluator_reads_a_known_geometry_positive_control() -> None:
    """求值器自己的对照:一段合成源码,两把尺的值是已知的。

    真 pod 的常量会随后续票改动,而这段不会 —— 它测的是"提取这件事对不对",与仓库状态无关。
    """
    src = (
        "WIN = (20, 60)\n"
        "HOLD = 20\n"
        "LB = 5\n"
        "STALE = 90\n"
        "def go():\n"
        "    embargo = max(max(WIN), HOLD, STALE // 3)\n"
        "    return run_experiment(sig, b, lookback=LB, holding=HOLD, embargo=embargo)\n"
    )
    tree = ast.parse(src)
    env = _module_consts(tree)
    (expr,) = _embargo_assignments(tree)

    assert env["WIN"] == (20, 60)
    assert _value(expr, env) == 60  # max(60, 20, 30)
    assert max(env["LB"], env["HOLD"]) == 20  # harness 那把尺
    assert _declared_pairs(tree) == {("LB", "HOLD")}


def test_the_evaluator_refuses_what_it_cannot_read_positive_control() -> None:
    """它不认的东西必须炸,不能猜 —— 一个静默返回 0 的求值器会把任意 pod 判成错位。"""
    env: dict[str, Any] = {"A": 3}

    with pytest.raises(UnresolvableError):
        _value(ast.parse("A + B", mode="eval").body, env)  # B 没定义
    with pytest.raises(UnresolvableError):
        _value(ast.parse("len(A)", mode="eval").body, env)  # 不认的调用
