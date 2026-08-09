"""每一条缺陷主张都必须携带可执行的证伪探针(ADR-0012)。

一次架构评审的 8 条主张里 3 条被证伪、2 条被修正 —— 62%。每一条被证伪的主张都离一次廉价的
证伪检查只差一步,而那一步没跑就先报了。本文件是那条规矩的机器形式。

注意本文件自己也遵守它测的规矩:下面既有"闸能抓到问题"的用例,也有"闸能保持绿色"的用例。
一道永远红的闸和一道永远绿的闸一样没用,而只测其中一侧的测试无法区分二者。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from quant.probes import (
    LEGACY_UNPROBED_BUGS,
    audit_probes,
    open_bug_tickets,
    probe_path,
    probe_shape,
    silent_skip_verdict,
)

_CLAIM = """
import pytest

@pytest.mark.xfail(strict=True, reason="qs-x: the defect")
def test_the_defect_is_gone() -> None:
    assert False

def test_the_detector_fires_positive_control() -> None:
    assert True
"""

_REPO_ROOT = Path(__file__).resolve().parents[2]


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


# --------------------------------------------------------------------------------------
# 哑探针:会把自己变成 skipped 的形状(qs-e1nu.22)
#
# strict xfail 裁决「红」与「绿(XPASS)」两种结局,**skipped 是它唯一不管的那一种**。
# 下面同样是正反两侧:闸要抓得住会失声的形状,也要放得过正确处理 Skipped 的写法 ——
# 只测其中一侧的测试无法区分「能抓」和「见谁都咬」。
# --------------------------------------------------------------------------------------


def _probe_with(tmp_path: Path, body: str) -> Path:
    p = tmp_path / "probe.py"
    p.write_text(body, encoding="utf-8")
    return p


def test_a_probe_that_swallows_baseexception_is_reported(tmp_path: Path) -> None:
    """探针的裁决本身走 ``BaseException``:``Skipped`` 与 ``pytest.fail()`` 的 ``Failed``
    都不是 ``Exception`` 的子类。吞掉它 = 一个不可能红的阳性对照。"""
    p = _probe_with(
        tmp_path,
        "def test_x_positive_control() -> None:\n    try:\n        assert False\n"
        "    except BaseException:\n        pass\n",
    )

    (why,) = probe_shape(p).silent_skips

    assert "BaseException" in why


def test_a_bare_except_is_reported_too(tmp_path: Path) -> None:
    """裸 ``except`` 与 ``except BaseException`` 是同一件事,只是少写了名字。"""
    p = _probe_with(
        tmp_path, "def test_x() -> None:\n    try:\n        pass\n    except:\n        pass\n"
    )

    assert probe_shape(p).silent_skips


def test_a_module_level_skip_is_reported(tmp_path: Path) -> None:
    """最狠的一种:整个文件一次性消失,而 AST 上它仍是形状完美的探针。"""
    p = _probe_with(tmp_path, 'import pytest\n\npytest.skip("no data", allow_module_level=True)\n')

    (why,) = probe_shape(p).silent_skips

    assert "pytest.skip()" in why


def test_a_skipif_on_the_claim_is_reported(tmp_path: Path) -> None:
    """skip 先于 xfail 结算 —— 主张在条件不满足的机器上根本不被裁决,而 CI 常常就是那台机器。"""
    p = _probe_with(
        tmp_path,
        "import pytest\n\n"
        '@pytest.mark.skipif(True, reason="no key")\n'
        '@pytest.mark.xfail(strict=True, reason="qs-x")\n'
        "def test_x() -> None:\n    assert False\n",
    )

    (why,) = probe_shape(p).silent_skips

    assert "pytest.mark.skipif" in why


def test_an_importorskip_is_reported(tmp_path: Path) -> None:
    """「装不上就算了」对普通测试是体贴,对探针是把主张换成一行安静的绿。"""
    p = _probe_with(
        tmp_path, 'import pytest\n\nnautilus = pytest.importorskip("nautilus_trader")\n'
    )

    assert probe_shape(p).silent_skips


def test_a_silent_skip_shape_reaches_the_ticket_level_audit(tmp_path: Path) -> None:
    """形状判据要真的接到闸上 —— 一个只在单测里响的检查不是闸。"""
    r = _repo(tmp_path, [_bug("qs-aaa")])
    probe_path("qs-aaa", root=r).write_text(
        _CLAIM + '\ndef test_y() -> None:\n    pytest.skip("later")\n', encoding="utf-8"
    )

    kinds = {g.kind for g in audit_probes(root=r, allow=frozenset())}

    assert kinds == {"silent-skip"}


def test_translating_an_escaped_skip_into_a_failure_is_not_flagged(tmp_path: Path) -> None:
    """假阳性方向:qs-e1nu.19 立下的**正确**写法 —— 就地把逃出来的 ``Skipped`` 翻译成失败。

    这是本判据最容易伤到的人:一个认真处理了 Skipped 的作者。他写的
    ``except pytest.skip.Exception`` 点名了要拦的异常,和裸捕 ``BaseException`` 不是一回事。
    """
    p = _probe_with(
        tmp_path,
        "import pytest\n\n"
        "def test_x() -> None:\n"
        "    try:\n"
        "        with pytest.raises(ValueError):\n"
        "            boom()\n"
        "    except pytest.skip.Exception as exc:\n"
        '        pytest.fail(f"被吞成了 skip:{exc}")\n',
    )

    assert probe_shape(p).silent_skips == ()


def test_every_probe_in_the_repo_is_free_of_silent_skips() -> None:
    """全量零误报 + 全量真守卫:仓里每一个探针文件都过这道判据。

    比只门开放缺陷票更宽一格是**故意**的 —— 票关掉之后探针留下来当回归守卫,
    而一条哑掉的回归守卫和没有守卫一样,谁也不会发现。
    """
    probes = sorted((_REPO_ROOT / "tests" / "probes").glob("test_*.py"))
    assert len(probes) > 10, "探针目录空了 —— 下面那条断言会变成空真"

    flagged = {p.name: probe_shape(p).silent_skips for p in probes if probe_shape(p).silent_skips}

    assert not flagged, f"这些探针会把自己变成 skip:{flagged}"


@pytest.mark.parametrize("ticket", ["qs-aaa", "qs-e1nu.19", "qs-x.1.2", "qs-a-b.c"])
def test_a_probe_filename_is_always_a_valid_module_name(ticket: str) -> None:
    """文件名就是模块名:pytest 拿 basename 去 ``import_module``,点号是包分隔符。
    一道要求「装不进 pytest 的文件名」的闸,唯一的出路是绕过它。"""
    assert probe_path(ticket).stem.isidentifier(), probe_path(ticket).name


# --------------------------------------------------------------------------------------
# 结局守卫:AST 看不见的那一半(tests/probes/conftest.py)
# --------------------------------------------------------------------------------------


class _FakeReport:
    """够 :func:`pytest_runtest_makereport` 用的最小报告体。"""

    def __init__(self, outcome: str, *, wasxfail: str | None = None) -> None:
        self.nodeid = "tests/probes/test_qs_x.py::test_claim"
        self.outcome = outcome
        self.longrepr: object = ("f.py", 3, "Skipped: 没 key")
        if wasxfail is not None:
            self.wasxfail = wasxfail

    @property
    def skipped(self) -> bool:
        return self.outcome == "skipped"


def _drive_the_guard(report: _FakeReport) -> _FakeReport:
    """按 pluggy 的 wrapper 协议驱动那个 hook —— 测的是真的钩子,不是它的复制品。"""
    from tests.probes.conftest import pytest_runtest_makereport

    gen = pytest_runtest_makereport(item=None, call=None)  # type: ignore[arg-type]
    next(gen)
    try:
        gen.send(report)
    except StopIteration as stop:
        return stop.value  # type: ignore[no-any-return]
    raise AssertionError("守卫没有在一次 yield 之后结束")


def test_the_runtime_guard_turns_a_skipped_probe_into_a_failure() -> None:
    """qs-e1nu.19 的实测陷阱:``Skipped`` 由被调用方抛出、穿过 ``pytest.raises`` 逃出探针体。
    AST 看不见它,结局看得见 —— 所以在结局层面拦。"""
    out = _drive_the_guard(_FakeReport("skipped"))

    assert out.outcome == "failed"
    assert "哑探针" in str(out.longrepr)


def test_the_runtime_guard_leaves_a_real_xfail_alone_positive_control() -> None:
    """闸必须能变绿:pytest 用同一个 ``skipped`` outcome 记 xfail,而那正是探针**正常工作**的样子。
    分不清这两者的守卫会把每一条红探针都变成假红。"""
    out = _drive_the_guard(_FakeReport("skipped", wasxfail="qs-x: the defect"))

    assert out.outcome == "skipped"


def test_the_runtime_guard_leaves_a_passing_probe_alone_positive_control() -> None:
    out = _drive_the_guard(_FakeReport("passed"))

    assert out.outcome == "passed"


def test_the_silent_skip_verdict_says_what_to_do_next() -> None:
    """一条只说「不许」的失败信息会被当成噪声绕过 —— 它必须带着下一步。"""
    text = silent_skip_verdict("tests/probes/test_qs_x.py::test_claim", "Skipped: 没 key")

    assert "qs-e1nu.19" in text
    assert "pytest.fail" in text
    assert "tests/probes/test_qs_x.py::test_claim" in text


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
