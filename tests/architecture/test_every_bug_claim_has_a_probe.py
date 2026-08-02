"""每一条缺陷主张都必须携带可执行的证伪探针(ADR-0012)。

一次架构评审的 8 条主张里 3 条被证伪、2 条被修正 —— 62%。每一条被证伪的主张都离一次廉价的
证伪检查只差一步,而那一步没跑就先报了。本文件是那条规矩的机器形式。

注意本文件自己也遵守它测的规矩:下面既有"闸能抓到问题"的用例,也有"闸能保持绿色"的用例。
一道永远红的闸和一道永远绿的闸一样没用,而只测其中一侧的测试无法区分二者。
"""

from __future__ import annotations

import json
from pathlib import Path

from quant.probes import (
    LEGACY_UNPROBED_BUGS,
    audit_probes,
    open_bug_tickets,
    probe_path,
)

_CLAIM = """
import pytest

@pytest.mark.xfail(strict=True, reason="qs-x: the defect")
def test_the_defect_is_gone() -> None:
    assert False

def test_the_detector_fires_positive_control() -> None:
    assert True
"""


def _repo(tmp_path: Path, tickets: list[dict[str, str]]) -> Path:
    """一个只有票据镜像的最小仓 —— 让闸可以在不依赖 bd 的情况下被测。"""
    d = tmp_path / "repo"
    (d / "research" / "backlog").mkdir(parents=True)
    (d / "research" / "backlog" / "tickets.jsonl").write_text(
        "\n".join(json.dumps(t) for t in tickets), encoding="utf-8"
    )
    (d / "tests" / "probes").mkdir(parents=True)
    return d


def _bug(tid: str, status: str = "open") -> dict[str, str]:
    return {"id": tid, "issue_type": "bug", "status": status, "title": tid}


def test_an_open_bug_without_a_probe_is_reported(tmp_path: Path) -> None:
    """核心契约:立缺陷票之前必须先写出能变红的探针。"""
    r = _repo(tmp_path, [_bug("qs-aaa")])

    (gap,) = audit_probes(root=r, allow=frozenset())

    assert (gap.ticket, gap.kind) == ("qs-aaa", "missing")


def test_a_probe_without_a_strict_xfail_claim_is_reported(tmp_path: Path) -> None:
    """一个存在但不断言任何东西的探针比没有更危险——它看起来已经守住了。"""
    r = _repo(tmp_path, [_bug("qs-aaa")])
    probe_path("qs-aaa", root=r).write_text("def test_nothing() -> None:\n    assert True\n")

    kinds = {g.kind for g in audit_probes(root=r, allow=frozenset())}

    assert "no-claim" in kinds


def test_a_non_strict_xfail_does_not_count(tmp_path: Path) -> None:
    """非 strict 的 xfail 在缺陷被修好时**不会**变红,于是没人回来关票——
    探针就退化成了一条永久的沉默豁免。"""
    r = _repo(tmp_path, [_bug("qs-aaa")])
    probe_path("qs-aaa", root=r).write_text(
        "import pytest\n\n"
        '@pytest.mark.xfail(reason="qs-aaa")\n'
        "def test_x() -> None:\n    assert False\n\n"
        "def test_positive_control() -> None:\n    assert True\n"
    )

    kinds = {g.kind for g in audit_probes(root=r, allow=frozenset())}

    assert "no-claim" in kinds


def test_a_probe_without_a_positive_control_is_reported(tmp_path: Path) -> None:
    """qs-ge8a 的教训:一个探测不到已知缺陷的探针,可能一直在量别的东西,
    而它看起来完全正常。"""
    r = _repo(tmp_path, [_bug("qs-aaa")])
    probe_path("qs-aaa", root=r).write_text(
        "import pytest\n\n"
        '@pytest.mark.xfail(strict=True, reason="qs-aaa")\n'
        "def test_x() -> None:\n    assert False\n"
    )

    kinds = {g.kind for g in audit_probes(root=r, allow=frozenset())}

    assert kinds == {"no-control"}


def test_a_well_formed_probe_is_clean(tmp_path: Path) -> None:
    """闸必须能变绿——否则它不是闸,是墙。"""
    r = _repo(tmp_path, [_bug("qs-aaa")])
    probe_path("qs-aaa", root=r).write_text(_CLAIM)

    assert audit_probes(root=r, allow=frozenset()) == []


def test_only_bugs_are_gated(tmp_path: Path) -> None:
    """task/feature 不是缺陷主张:它们说"应该有 X",不说"X 是坏的"。
    对它们要探针会让这道闸对所有在建工作常亮。"""
    r = _repo(
        tmp_path,
        [
            {"id": "qs-t", "issue_type": "task", "status": "open", "title": "t"},
            {"id": "qs-f", "issue_type": "feature", "status": "open", "title": "f"},
        ],
    )

    assert audit_probes(root=r, allow=frozenset()) == []


def test_a_closed_bug_needs_nothing(tmp_path: Path) -> None:
    r = _repo(tmp_path, [_bug("qs-aaa", status="closed")])

    assert audit_probes(root=r, allow=frozenset()) == []


def test_the_allowlist_only_shrinks(tmp_path: Path) -> None:
    """一条陈旧的豁免正是下一次遗漏的藏身处——已经有探针的票留在白名单里会被自身报出。
    与 test_legacy_allowlist_only_shrinks / LEGACY_UNCHARGED_PODS 同一条纪律。"""
    r = _repo(tmp_path, [_bug("qs-aaa")])
    probe_path("qs-aaa", root=r).write_text(_CLAIM)

    (gap,) = audit_probes(root=r, allow=frozenset({"qs-aaa"}))

    assert gap.kind == "stale-allow"


def test_the_shipped_allowlist_is_accurate() -> None:
    """随仓发布的白名单里,每一条都必须**此刻仍然没有探针**。"""
    stale = [g.ticket for g in audit_probes(root=".") if g.kind == "stale-allow"]

    assert not stale, f"这些票已经有探针了,请从 LEGACY_UNPROBED_BUGS 移除:{stale}"


def test_no_new_bug_ticket_escapes_the_gate() -> None:
    """本仓的真实状态:白名单之外的每一张开放缺陷票都必须带探针。

    这条守的是"债务可见但不可增长"——存量补探针是各票自己的工作,
    但**新立的缺陷票必须当场带探针**。
    """
    gaps = [str(g) for g in audit_probes(root=".") if g.kind != "stale-allow"]

    assert not gaps, "缺陷主张没有可执行探针(ADR-0012):\n  " + "\n  ".join(gaps)


def test_the_ticket_source_degrades_to_the_committed_mirror(tmp_path: Path) -> None:
    """云端 CI 装不了 bd。闸必须在只有已提交镜像时也能工作,否则它在唯一一个
    没人能绕过的地方失效。"""
    r = _repo(tmp_path, [_bug("qs-mirror-only")])

    assert open_bug_tickets(root=r) == ["qs-mirror-only"]


def test_the_legacy_backlog_is_fully_paid_off() -> None:
    """存量已清零 —— 现在**任何**白名单条目都是一次需要交代的倒退。

    这条最初写的是反过来的:「白名单不许为空」,防的是有人清空它当作修复。它在本轮
    正确地响了一次 —— 而这次为空的原因不是绕过,是 v0.8 评审那批票**每一张都真的补上了
    可执行探针**(qs-3dwd / qs-pj1g / qs-t435 / qs-un46 / qs-zzrq / qs-zadr / qs-q3dn /
    qs-g8ml / qs-pg3r / qs-sa5e,11 张里 10 张,qs-eqnr 已修复关票)。

    所以断言反了个方向,而**强度只增不减**:从「别假装没有存量」变成「存量是零,
    再出现就必须解释」。若哪天真需要再加豁免,这条会先红,那正是该说明理由的时刻。
    """
    assert not LEGACY_UNPROBED_BUGS, (
        f"存量已在 2026-08-01 清零;新增豁免需要理由:{sorted(LEGACY_UNPROBED_BUGS)}"
    )
