"""The drawdown clause is a no-op: `max_dd <= 0.30` compares against a number that is always
negative (qs-jdrb).

`compute_metrics` stores the **signed trough**, not the magnitude -- `metrics.py:93` writes
`max_dd = float(dd.min())`, and `dd = equity / equity.cummax() - 1` is <= 0 pointwise. So
`r["max_dd"] <= 0.30` is true for **any possible stored value**: a -95% drawdown and a -1%
drawdown are indistinguishable under this gate. The (I).1 criteria of podA:291 / podD:475 /
podE:331 / podG:312 were all this bare comparison, and the drawdown clause has not rejected
anything since it landed. podF:320 was fixed once and left a comment (`# max_drawdown is stored
negative`), but it was never back-propagated to the sibling pods; podF2:514 / podI:734 /
podJ:824 / podC:420 use abs correctly. This ticket fills in those four places (the same abs +
the same comment), and this file goes from claim to guard.

**Why not import these eval.py files**: at top level they pull the whole research dependency
chain (`quant.data.options` / `quant.experiment.harness` / scipy), a twenty-second cold import,
while what is under test is a pure dict function. Here `ast` **extracts `_self_judge` from the
source and compiles it on its own**, and feeds it a hand-built arm -- millisecond-level, offline,
never touching fornax.

**The criterion is behaviour, not syntax.** "Whether the left side of the comparison is wrapped
in abs" is only the shape of this particular defect; what really has to be asserted is that
**the clause binds on negative values** -- some reachable stored value makes it false. So the
probe asks directly: "an arm with a -50% drawdown -- does (I).1 accept it?" Accepting = the
clause is not in effect. This criterion also accepts any semantically correct spelling
(`abs(dd) <= 0.30`, `dd >= -0.30`, take the magnitude before storing), whereas a syntactic
criterion would misjudge the latter two as unfixed.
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

#: The four pods whose drawdown clause has **no** abs -- the claim of this ticket.
_BARE = ("podA_cn_vrp", "podD_margin_flow", "podE_billboard_flow", "podG_shareholder_count")
#: The two pods whose drawdown clause **already has** abs -- positive control (proves this rig
#: can recognize what "the clause is in effect" looks like).
_GUARDED = ("podF_preannounce_drift", "podI_lockup_supply")

#: A drawdown that wrecks the account. Far outside the 0.30 gate -- any clause in effect must
#: reject it.
_RUINOUS_DD = -0.50
#: A drawdown inside the gate. Every arm must pass (I).1 at this value -- it is the evidence
#: that "all the other clauses are already satisfied".
_SURVIVABLE_DD = -0.05


# ------------------------------------------------------------------ extracting the criterion ----
def _judge_ast(pod: str) -> tuple[str, ast.FunctionDef]:
    """(the pod's eval.py source, its `_self_judge` definition)."""
    src = (_PODS / pod / "eval.py").read_text(encoding="utf-8")
    (fn,) = [
        n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "_self_judge"
    ]
    return src, fn


def _judge(pod: str) -> Callable[[dict[str, Any]], dict[str, Any]]:
    """Compile `_self_judge` on its own into a callable -- without importing the module it lives in.

    The criterion function depends only on `np` and builtins; `from __future__ import annotations`
    keeps the annotations in the signature from being evaluated, so `typing.Any` need not enter
    the namespace either.
    """
    src, fn = _judge_ast(pod)
    segment = ast.get_source_segment(src, fn)
    assert segment is not None, f"{pod}: cannot get the source segment of _self_judge"
    namespace: dict[str, Any] = {"np": np}
    # What gets compiled is a source segment already committed in this repo, not external input.
    exec(
        compile("from __future__ import annotations\n" + segment, f"<{pod}:_self_judge>", "exec"),
        namespace,
    )
    return namespace["_self_judge"]  # type: ignore[no-any-return]


# ------------------------------------------------------------------------------------ arms -----
# Every arm is built so that, apart from drawdown, every clause of (I).1 is satisfied; (I).2 is
# deliberately not satisfied (corr ~ 1), so the truth of the I1 bit is decided by the drawdown
# clause alone. The positive control on `_SURVIVABLE_DD` below pins exactly that.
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
    """The podI criterion consumes the whole result tree (it picks the best deployable arm
    itself), so here we give it a minimal one."""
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
    """Run the pod's criterion function and pull out the (I).1 bit (the key name differs by pod:
    I1_alpha / I1_independent_alpha)."""
    verdict = _judge(pod)(_ARM[pod](max_dd))
    (key,) = [k for k in verdict if k.startswith("I1")]
    return bool(verdict[key])


# ---------------------------------------------------------------------------------- claims -----
# When the ticket was filed these four were four `xfail(strict=True)` on `_BARE`, all red (the
# defect was there); after adding abs all XPASSed, so the marker was removed and they were merged
# with `_GUARDED` -- they go from "claims" to **permanent regression guards**: the day someone
# writes the bare comparison back, this goes red at once. Before the merge the two `_GUARDED`
# cases were themselves the positive control: the same -50% arm fed to podF / podI, which
# **already take the magnitude**, must be rejected -- without it, four reds could only say "some
# criterion said False", not whether it was the drawdown clause that said it. After the fix the
# two groups behave the same, and writing them apart would hint at a difference that no longer
# exists.
@pytest.mark.parametrize("pod", _BARE + _GUARDED)
def test_every_judge_refuses_a_ruinous_drawdown(pod: str) -> None:
    """An arm with a -50% drawdown: no pod's (I).1 may let it through."""
    assert _i1(pod, _RUINOUS_DD) is False


# ------------------------------------------------------------------------ positive controls --
@pytest.mark.parametrize("pod", _BARE + _GUARDED)
def test_every_arm_clears_every_other_clause_positive_control(pod: str) -> None:
    """The most important control: swap the drawdown for an in-gate -5%, and **all six criteria
    give I1 = True**.

    This pins the attribution -- every arm's Sharpe / worst-fold / parameter stability already
    passes, so I1 going False in the test above can only be the drawdown clause speaking. It is
    green both before and after the fix (abs(-0.05) = 0.05 <= 0.30).
    """
    assert _i1(pod, _SURVIVABLE_DD) is True


def test_the_stored_drawdown_is_a_signed_trough_positive_control() -> None:
    """Pin the premise: what is stored in `max_dd` is the signed trough, not the magnitude.

    The last line is the whole content of this ticket -- a -50% drawdown **still passes the
    gate** under the bare clause.
    """
    equity = pd.Series([1.0, 2.0, 1.0, 1.5])  # peak 2.0 -> trough 1.0

    result = compute_metrics(equity)

    assert result.max_drawdown == pytest.approx(-0.50)
    assert (
        result.max_drawdown <= 0.30
    )  # bare comparison: a halving still "passes" the drawdown gate


def _drawdown_clauses(pod: str) -> list[ast.Compare]:
    """The expressions in the criterion function that "compare max_dd against 0.30" (aliases
    expanded by following local assignments inside the function)."""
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
    """Whether this expression (after expanding local aliases) ends up reading `max_dd`."""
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
    """Pin the location: in each criterion there is exactly one expression that "compares the
    drawdown against 0.30".

    With it, the behaviour probe points at a concrete clause that can be found and changed, not
    at a diffuse "criterion behaviour". It is insensitive to the fix -- adding abs does not change
    this count -- so it stays green once fixed.
    """
    assert len(_drawdown_clauses(pod)) == 1
