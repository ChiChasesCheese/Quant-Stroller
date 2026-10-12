"""一个 pod 出了判决,就必须能追到 ledger 里去(qs-pfpf)。

`quant check-ledger-charges`(qs-rl86)抓的是「scratch **目录**里有 canonical 没见过的行」。
它抓不到更彻底的一种:**压根没写过任何 ledger**。`margin_flow` / `billboard_flow` /
`earnings_preannouncement` 就是这一类 —— 有 pod、有 results JSON、有 `verdict_gates`,
ledger 里一行都没有。

盘点暴露了根因,而它比「有人忘了」更结构性:**老 pod 的 results JSON 里根本没有 `family` 字段**
(只有 `label` / `verdict_gates` / `headline_sharpe_5fold_oos`),而 pod 的 ledger 目录是
gitignored 的(实体在 fornax)。**没有任何东西把 pod 的产出绑到一个 family 上**,所以计费漏了
也无从发现 —— 这正是它能一直静默的原因。

于是判据分两段,都只依赖**已提交**的文件,因此在云端 CI 里也成立:

1. 出了判决就**必须声明 family** —— 否则这次搜索永远无法归属;
2. 声明了 family 却在 ledger 里零行 —— 搜索发生了但没计费。

存量用「只能变短的白名单」处理(仓内 `test_layer_discipline` 已有同一模式):债务可见、不可增长,
而闸今天就能是绿的。**一道一直红的闸等于没有闸。**
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from quant.experiment.ledger import pod_verdicts_without_ledger


def _pod(root: Path, name: str, payload: dict[str, object]) -> Path:
    d = root / name
    d.mkdir(parents=True)
    (d / "results.json").write_text(json.dumps(payload))
    return d


def _ledger(families: list[str]) -> pd.DataFrame:
    return pd.DataFrame([{"exp_id": f"e{i}", "family": f} for i, f in enumerate(families)])


def test_a_pod_that_declared_a_verdict_but_no_family_is_unattributable(tmp_path: Path) -> None:
    """没有 family,这次搜索永远无法归属到任何方向——这是静默漏计费的根因,不是小瑕疵。"""
    _pod(tmp_path, "podX", {"label": "x", "verdict_gates": {"deflated_sharpe": "fail"}})

    (f,) = pod_verdicts_without_ledger(tmp_path, _ledger(["other"]))

    assert f.pod == "podX"
    assert f.family is None
    assert "family" in f.reason


def test_a_declared_family_with_zero_ledger_rows_is_reported(tmp_path: Path) -> None:
    """搜索发生了(有判决),却一行都没进 ledger。"""
    _pod(tmp_path, "podY", {"family": "never_gated", "verdict": "REJECT"})

    (f,) = pod_verdicts_without_ledger(tmp_path, _ledger(["something_else"]))

    assert (f.pod, f.family) == ("podY", "never_gated")
    assert "ledger" in f.reason


def test_a_pod_whose_family_is_in_the_ledger_is_clean(tmp_path: Path) -> None:
    """这道闸必须能变绿。"""
    _pod(tmp_path, "podZ", {"family": "charged", "verdict": "REJECT"})

    assert pod_verdicts_without_ledger(tmp_path, _ledger(["charged"])) == []


def test_a_pod_with_no_verdict_yet_is_not_a_finding(tmp_path: Path) -> None:
    """一个还没跑出判决的 pod 目录(只有 README / 规格)不欠任何计费——
    对它报警会让这道闸对所有在建工作常亮。"""
    d = tmp_path / "podPlanned"
    d.mkdir()
    (d / "README.md").write_text("spec only, nothing has run")

    assert pod_verdicts_without_ledger(tmp_path, _ledger([])) == []


def test_the_legacy_allowlist_suppresses_known_debt(tmp_path: Path) -> None:
    """存量债务可见但不挡路;新增的必须立刻红。"""
    _pod(tmp_path, "podOld", {"label": "x", "verdict_gates": {}})
    _pod(tmp_path, "podNew", {"label": "y", "verdict_gates": {}})

    found = pod_verdicts_without_ledger(tmp_path, _ledger([]), allow={"podOld"})

    assert [f.pod for f in found] == ["podNew"]


def test_an_allowlisted_pod_that_got_fixed_is_reported_as_stale(tmp_path: Path) -> None:
    """白名单只能变短。一个已经修好的条目留在名单里,就是下一次遗漏的藏身处——
    与 `test_legacy_allowlist_only_shrinks` 同一条纪律。"""
    _pod(tmp_path, "podFixed", {"family": "charged", "verdict": "REJECT"})

    found = pod_verdicts_without_ledger(tmp_path, _ledger(["charged"]), allow={"podFixed"})

    assert [f.pod for f in found] == ["podFixed"]
    assert "allowlist" in found[0].reason


def test_the_family_can_be_nested_anywhere_in_the_json(tmp_path: Path) -> None:
    """不同 pod 的 JSON 结构不一样;归属不该因为嵌套深度而失败。"""
    _pod(tmp_path, "podNested", {"meta": {"run": {"family": "deep_fam"}}, "verdict": "REJECT"})

    (f,) = pod_verdicts_without_ledger(tmp_path, _ledger(["other"]))

    assert f.family == "deep_fam"


def test_the_shipped_allowlist_is_accurate_and_only_shrinks() -> None:
    """白名单里的每一条都必须**此刻仍然欠账**。一条已修好却留着的条目,就是下一次遗漏的藏身处
    ——与 `test_legacy_allowlist_only_shrinks` 同一条纪律,也是这道闸不会退化成摆设的原因。"""
    from quant.experiment.ledger import (
        LEGACY_UNCHARGED_PODS,
        load_ledger,
        readable_ledger,
    )

    pods = Path("research/pods")
    if not pods.is_dir():  # a checkout without the research zone
        return
    stale = [
        f.pod
        for f in pod_verdicts_without_ledger(
            pods, load_ledger(readable_ledger()), allow=LEGACY_UNCHARGED_PODS
        )
        if "allowlist" in f.reason
    ]
    assert not stale, (
        f"these pods are charged now — remove them from LEGACY_UNCHARGED_PODS: {stale}"
    )


def test_no_pod_outside_the_allowlist_is_uncharged() -> None:
    """新增的 pod 必须立刻红。这条守的是「债务可见但不可增长」。"""
    from quant.experiment.ledger import (
        LEGACY_UNCHARGED_PODS,
        load_ledger,
        readable_ledger,
    )

    pods = Path("research/pods")
    if not pods.is_dir():
        return
    new = [
        str(f)
        for f in pod_verdicts_without_ledger(
            pods, load_ledger(readable_ledger()), allow=LEGACY_UNCHARGED_PODS
        )
        if "allowlist" not in f.reason
    ]
    assert not new, "a pod reached a verdict the ledger cannot account for:\n  " + "\n  ".join(new)


# ---------------------------------------------------------------------------------------------
# qs-6yyk.25: same question, a second, independent instrument.
#
# Everything above reads pod RESULTS JSON (whichever `family`/`verdict_gates` key it happens to
# nest under) against whichever ledger `readable_ledger()` resolves to — canonical
# (`~/.quant/ledger`) when present, since that is what a developer machine actually has. That
# instrument is unusable from a fresh CI checkout: canonical lives outside every worktree, so a
# cloud runner sees only the mirror it just cloned.
#
# This second instrument reads pod eval.py SOURCE CODE (every `family=` literal it writes,
# resolved through simple ``FAMILY = "..."``-style indirection — see
# `scripts/backfill_ledger_source_script.literals_in_script`) against the COMMITTED MIRROR
# (`research/ledger_snapshot.parquet`) specifically, so it is honest in CI too. It is narrower in
# one way (module-level string constants only — a family built from an f-string or a loop is
# invisible here, same trade-off `scripts/backfill_ledger_source_script.py` makes) and broader in
# another (every family literal a script writes, not just the first one `_find_family` happens to
# find in a JSON blob).
#
# The two instruments can disagree, and here they do: podG_shareholder_count's `shareholder_count`
# family is measured PRESENT in this mirror (and in canonical) by this instrument, while the
# JSON-based `pod_verdicts_without_ledger` above still carries it on `LEGACY_UNCHARGED_PODS` as
# uncharged. That discrepancy is left exactly as measured — reconciling it is `qs-pfpf`'s
# allowlist, not this ticket's job (qs-6yyk.25 is instructed to report facts, not invent
# verdicts). podB/C/G/H/O below are asserted PRESENT precisely so a future change that breaks
# either instrument's plumbing shows up as a *different* kind of failure than an xfail flipping
# XPASS.
def _literals_in_script(path: Path) -> frozenset[str]:
    from scripts.backfill_ledger_source_script import literals_in_script

    families, _exp_ids = literals_in_script(path)
    return frozenset(families)


def _mirror_family_index() -> pd.DataFrame:
    from quant.experiment.ledger import MIRROR_SNAPSHOT

    return pd.read_parquet(MIRROR_SNAPSHOT)


#: (pod, family literal) pairs measured absent from `research/ledger_snapshot.parquet` at the
#: time this test was written (2026-08-18). Confirmed absent from the developer-machine canonical
#: ledger too, EXCEPT `cn_ew_bench` (present in canonical, just not yet re-synced into this git
#: snapshot — `scripts/refresh_ledger_mirror.py` closes that one; it is listed here anyway
#: because the AC for this instrument is "in the committed mirror", not "anywhere on some
#: machine"). podA/D/E are the pods qs-6yyk.25 was filed to confirm; F/F2/I/J/K/L are what "and
#: any others you find" turned up along the way — mostly the `cn_ew_bench` benchmark family
#: several pods share, and one continuation family (`earnings_preannounce_neutral`, written by
#: both podF2 and podL, a deliberate same-family weak-lead continuation per their own module
#: docstrings) that never independently reached the mirror either.
_MISSING_FROM_MIRROR: frozenset[tuple[str, str]] = frozenset(
    {
        ("podA_cn_vrp", "cn_vrp_overlay"),
        ("podD_margin_flow", "margin_flow_long"),
        ("podD_margin_flow", "margin_flow_ls"),
        ("podD_margin_flow", "margin_flow_naked_long"),
        ("podE_billboard_flow", "billboard_flow"),
        ("podF_preannounce_drift", "cn_ew_bench"),
        ("podF_preannounce_drift", "earnings_preannouncement"),
        ("podF2_preannounce_neutral", "cn_ew_bench"),
        ("podF2_preannounce_neutral", "earnings_preannounce_neutral"),
        ("podI_lockup_supply", "cn_ew_bench"),
        ("podI_lockup_supply", "cn_lockup_supply"),
        ("podJ_call_auction", "cn_call_auction"),
        ("podJ_call_auction", "cn_ew_bench"),
        ("podK_futures_member", "cn_fut_tsmom_control"),
        ("podK_futures_member", "cn_futures_member"),
        ("podL_preannounce_tail", "cn_ew_bench"),
        ("podL_preannounce_tail", "earnings_preannounce_neutral"),
        # cn_ew_bench is an equal-weight benchmark, not a hypothesis trial; registered as debt
        # under qs-6yyk.25 per user decision 2026-10-12 (#716 restored podM's 23
        # cn_billboard_screen rows to the mirror but deliberately not its 2 benchmark rows).
        ("podM_billboard_screen", "cn_ew_bench"),
        # qs-2ytu.1 (Alpha Fleet podI2): the pod's run_experiment rows live in its fornax scratch
        # ledger; promotion into canonical + this mirror is the PM's merge-train step (POD_BRIEF
        # "Ledger" — pods never edit research/ledger_snapshot.parquet). The cn_lockup_supply entry
        # flips strict-XPASS the moment that promotion lands, together with podI's above: remove
        # both then. cn_ew_bench is the un-screened benchmark (1 trial) and follows the podM
        # decision above unless the PM chooses to mirror benchmark rows.
        ("podI2_lockup_v2", "cn_ew_bench"),
        ("podI2_lockup_v2", "cn_lockup_supply"),
    }
)


def _collect_pod_eval_family_params() -> list[object]:
    pods_dir = Path("research/pods")
    if not pods_dir.is_dir():
        return []
    params: list[object] = []
    for d in sorted(pods_dir.iterdir()):
        eval_py = d / "eval.py"
        if not eval_py.is_file():
            continue
        for family in sorted(_literals_in_script(eval_py)):
            marks: tuple[object, ...] = ()
            if (d.name, family) in _MISSING_FROM_MIRROR:
                marks = (
                    pytest.mark.xfail(
                        strict=True,
                        reason=(
                            f"qs-6yyk.25: {d.name} writes family={family!r} but it never "
                            "reached the committed mirror ledger (research/ledger_snapshot"
                            ".parquet) — the search happened, the charge is unaccounted for"
                        ),
                    ),
                )
            params.append(pytest.param(d.name, family, marks=marks, id=f"{d.name}-{family}"))
    return params


@pytest.mark.parametrize("pod, family", _collect_pod_eval_family_params())
def test_every_pod_eval_family_literal_reaches_the_mirror_ledger(pod: str, family: str) -> None:
    """Every ``family=`` literal a pod's ``eval.py`` actually writes must show up in the
    committed mirror ledger — independent of, and a stricter reading than,
    ``pod_verdicts_without_ledger`` above (see the module comment just before this block for how
    the two instruments differ and where they currently disagree)."""
    mirror_families = set(_mirror_family_index()["family"].astype(str))
    assert family in mirror_families, (
        f"{pod}'s eval.py writes family={family!r} via run_experiment, but no ledger row in "
        "research/ledger_snapshot.parquet carries that family — the search happened and the "
        "multiple-testing charge is unaccounted for"
    )
