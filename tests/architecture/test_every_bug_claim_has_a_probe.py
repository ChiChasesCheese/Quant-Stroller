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

import quant.probes as probes_mod
from quant.probes import (
    LEGACY_CLOSED_STILL_RED,
    LEGACY_UNPROBED_BUGS,
    STANDING_RED_MARKER,
    audit_probes,
    closed_bug_tickets,
    open_bug_tickets,
    probe_path,
    probe_shape,
    silent_skip_verdict,
    ticket_source,
    ticket_source_disagreement,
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
    """关票之后把探针一起删掉是合法收尾 —— 这条闸不管它要不要留。"""
    r = _repo(tmp_path, [_bug("qs-aaa", status="closed")])

    assert audit_probes(root=r, allow=frozenset()) == []


def test_the_allowlist_only_shrinks(tmp_path: Path) -> None:
    """一条陈旧的豁免正是下一次遗漏的藏身处——已经有探针的票留在白名单里会被自身报出。
    与 test_legacy_allowlist_only_shrinks / LEGACY_UNCHARGED_PODS 同一条纪律。"""
    r = _repo(tmp_path, [_bug("qs-aaa")])
    probe_path("qs-aaa", root=r).write_text(_CLAIM)

    (gap,) = audit_probes(root=r, allow=frozenset({"qs-aaa"}))

    assert gap.kind == "stale-allow"


def _verdict(headline: str, gaps: list[str]) -> str:
    """失败信息必须说出**这批票是谁答的**,否则一次假红无法在一读之内定位。

    实测(qs-1kwa 复审):`bd` 是优先源,而一台开发机的 bd 库可能停在会话开始那一刻 ——
    PR 合并后 bd 说票还 open、已提交镜像说 closed,于是同一棵干净的树上带陈旧 bd 的人看到红、
    CI(只有镜像)看到绿。**陈旧的源赢过新鲜的源**,而信息里没有一句能让他判断出「红的是
    票据数据,不是代码」。所以这里把取数口、它的新鲜度、以及两个源的分歧一并打出来。
    """
    lines = [headline, f"  票据取数口:{ticket_source()}"]
    for why, ids in ticket_source_disagreement().items():
        lines.append(f"  ⚠ bd 与已提交镜像不一致 — {why}: {', '.join(ids)}")
        lines.append("    (刷新:scripts/refresh_ticket_mirror.sh;或 bd dolt pull 让本机 bd 跟上)")
    lines.extend(f"  {g}" for g in gaps)
    return "\n".join(lines)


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

    assert not gaps, _verdict("缺陷主张没有可执行探针(ADR-0012)", gaps)


def test_the_ticket_source_degrades_to_the_committed_mirror(tmp_path: Path) -> None:
    """云端 CI 装不了 bd。闸必须在只有已提交镜像时也能工作,否则它在唯一一个
    没人能绕过的地方失效。"""
    r = _repo(tmp_path, [_bug("qs-mirror-only")])

    assert open_bug_tickets(root=r) == ["qs-mirror-only"]


# --------------------------------------------------------------------------------------
# 反方向:票关了,而探针还红着(qs-1kwa)
#
# 正方向守「立票必须带探针」,它天然会响。反方向**不会自己响**:strict xfail 在缺陷仍在时
# 是通过的,所以「关了但没修」在 CI 上就是一行安静的绿。qs-zadr 凭一个躺在未合并分支上的
# commit 被关掉,这个矛盾躺了 7 天没人发现 —— 下面这批用例是那道缺失的闸,同样两侧都测:
# 它要抓得住假关票,也要放得过具名声明的「故意留红」和已经收尾的票。
# --------------------------------------------------------------------------------------

_STANDING_RED_CLAIM = f"""
import pytest

@pytest.mark.xfail(strict=True, reason="{STANDING_RED_MARKER} qs-track: 留作迁移的强制收尾")
def test_the_defect_is_gone() -> None:
    assert False

def test_the_detector_fires_positive_control() -> None:
    assert True
"""

_HEALED_CLAIM = """
def test_the_defect_is_gone() -> None:
    assert True

def test_the_detector_fires_positive_control() -> None:
    assert True
"""


def test_a_closed_bug_whose_probe_is_still_xfailing_is_reported(tmp_path: Path) -> None:
    """核心契约(反方向):票关了,探针就不许还红着。

    这是 qs-zadr 的形状 —— 关票理由描述了一个修复,而那个修复躺在未合并的分支上。
    """
    r = _repo(tmp_path, [_bug("qs-aaa", status="closed")])
    probe_path("qs-aaa", root=r).write_text(_CLAIM)

    (gap,) = audit_probes(root=r, allow=frozenset(), standing_red_allow={})

    assert (gap.ticket, gap.kind) == ("qs-aaa", "closed-still-red")
    assert "test_the_defect_is_gone" in gap.detail  # 说清是**哪一条**主张还红着


def test_a_standing_red_declaration_is_honoured(tmp_path: Path) -> None:
    """闸必须能变绿:「故意留的红」是合法的,条件是它**具名声明**并指向追踪票。

    没有这条出口,这道闸会把 qs-shaj 那种设计上的强制函数一并判死 —— 那正是 qs-ge8a
    「把一切都判错」的失效模式。
    """
    r = _repo(tmp_path, [_bug("qs-aaa", status="closed")])
    probe_path("qs-aaa", root=r).write_text(_STANDING_RED_CLAIM)

    assert audit_probes(root=r, allow=frozenset(), standing_red_allow={}) == []


def test_a_non_strict_reason_does_not_smuggle_a_standing_red(tmp_path: Path) -> None:
    """声明要写在 ``reason`` 里,不是写在文件的任意角落 —— 注释里提一句不算数。"""
    r = _repo(tmp_path, [_bug("qs-aaa", status="closed")])
    probe_path("qs-aaa", root=r).write_text(
        f"# {STANDING_RED_MARKER} qs-track: 我在注释里说了\n" + _CLAIM
    )

    (gap,) = audit_probes(root=r, allow=frozenset(), standing_red_allow={})

    assert gap.kind == "closed-still-red"


def test_a_closed_bug_whose_probe_went_green_is_clean(tmp_path: Path) -> None:
    """正常收尾:修好 -> XPASS -> 摘标记 -> 关票。此后探针留下来当回归守卫,闸不该有意见。"""
    r = _repo(tmp_path, [_bug("qs-aaa", status="closed")])
    probe_path("qs-aaa", root=r).write_text(_HEALED_CLAIM)

    assert audit_probes(root=r, allow=frozenset(), standing_red_allow={}) == []


def test_an_open_bug_may_stay_red_positive_control(tmp_path: Path) -> None:
    """假阳性方向,也是这道闸最容易伤到的人:一张**还开着**的缺陷票,它的探针本来就该红。

    分不清这两者的闸会对所有在建工作常亮,而一道常亮的闸等于没有闸。
    """
    r = _repo(tmp_path, [_bug("qs-aaa", status="open")])
    probe_path("qs-aaa", root=r).write_text(_CLAIM)

    assert audit_probes(root=r, allow=frozenset(), standing_red_allow={}) == []


def test_blocked_and_deferred_are_not_closed(tmp_path: Path) -> None:
    """``blocked`` / ``deferred`` / ``in_progress`` 都还是在办的工作 —— 只有 ``closed`` 算关票。"""
    r = _repo(
        tmp_path,
        [_bug("qs-b", status="blocked"), _bug("qs-d", status="deferred")],
    )
    for tid in ("qs-b", "qs-d"):
        probe_path(tid, root=r).write_text(_CLAIM)

    assert closed_bug_tickets(root=r) == []
    assert audit_probes(root=r, allow=frozenset(), standing_red_allow={}) == []


def test_the_standing_red_inventory_only_shrinks(tmp_path: Path) -> None:
    """存量豁免的棘轮:一条已经不红的票留在名册里会被闸自己报出来。

    与 ``stale-allow`` / ``test_legacy_allowlist_only_shrinks`` / ``LEGACY_UNCHARGED_PODS``
    同一条纪律 —— 一条陈旧的豁免正是下一次遗漏的藏身处。
    """
    r = _repo(tmp_path, [_bug("qs-aaa", status="closed")])
    probe_path("qs-aaa", root=r).write_text(_HEALED_CLAIM)

    (gap,) = audit_probes(root=r, allow=frozenset(), standing_red_allow={"qs-aaa": "存量"})

    assert gap.kind == "stale-standing-red"


def test_a_reopened_ticket_leaves_the_inventory(tmp_path: Path) -> None:
    """重开之后正方向那道闸接手,名册里就不该再有它 —— 否则一张票同时挂在两条腿上。"""
    r = _repo(tmp_path, [_bug("qs-aaa", status="open")])
    probe_path("qs-aaa", root=r).write_text(_CLAIM)

    (gap,) = audit_probes(root=r, allow=frozenset(), standing_red_allow={"qs-aaa": "存量"})

    assert gap.kind == "stale-standing-red"


def test_the_reverse_gate_reads_the_committed_mirror_too(tmp_path: Path) -> None:
    """反方向也必须在只有已提交镜像时工作 —— 云端 CI 装不了 bd,而那是唯一没人能绕过的地方。"""
    r = _repo(tmp_path, [_bug("qs-mirror-closed", status="closed")])

    assert closed_bug_tickets(root=r) == ["qs-mirror-closed"]


def test_a_stale_live_bd_is_reported_as_a_disagreement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """陈旧的 **live bd** 是这道闸的另一个失效方向,而且是更坏的那个。

    实测形状(qs-1kwa 复审):PR 合并后 bd 说 `qs-zadr` 还 open、已提交镜像说 closed。因为
    `bd` 是**优先**源,陈旧的源赢过新鲜的源 —— 同一棵干净的树上,带陈旧 bd 的人看到闸红,
    CI(只有镜像)看到闸绿。镜像陈旧只是让闸**变瞎**(只漏不误);live bd 陈旧让它**假红**。

    所以「bd 答了,但与已提交镜像不一致」本身是一个**可报的状态**,而不是悄悄信 bd 的理由。
    """
    r = _repo(tmp_path, [_bug("qs-aaa", status="closed")])
    # bd 停在过去:它还认为 qs-aaa 是 open,而镜像已经说 closed。
    monkeypatch.setattr(
        probes_mod,
        "_bd_rows",
        lambda root, status: [{"id": "qs-aaa", "issue_type": "bug"}] if status == "open" else [],
    )

    disagreement = ticket_source_disagreement(root=r)

    assert disagreement, "陈旧的 bd 与镜像不一致,却没有被报出来"
    assert any("qs-aaa" in ids for ids in disagreement.values())


def test_agreement_between_bd_and_the_mirror_is_silent_positive_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """阳性对照:两个源一致时**不报** —— 一个逢人就响的分歧检测器会立刻被无视。"""
    r = _repo(tmp_path, [_bug("qs-aaa", status="closed")])
    monkeypatch.setattr(
        probes_mod,
        "_bd_rows",
        lambda root, status: [{"id": "qs-aaa", "issue_type": "bug"}] if status == "closed" else [],
    )

    assert ticket_source_disagreement(root=r) == {}


def test_without_bd_there_is_nothing_to_disagree_with_positive_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """阳性对照:CI 那条路径(没有 bd)恒空 —— 只剩一个源,谈不上分歧,也就不该有噪声。"""
    r = _repo(tmp_path, [_bug("qs-aaa", status="closed")])
    monkeypatch.setattr(probes_mod, "_bd_rows", lambda root, status: None)

    assert ticket_source_disagreement(root=r) == {}
    assert ticket_source(root=r).kind == "mirror"


def test_the_failure_text_names_which_source_answered() -> None:
    """失败信息必须自带取数口 —— 否则一次假红要靠人去想「是不是我的 bd 旧了」。"""
    text = _verdict("headline", ["qs-x: something"])

    assert "票据取数口" in text
    assert ticket_source().kind in text


def test_a_stale_mirror_cannot_make_the_two_legs_contradict(tmp_path: Path) -> None:
    """陈旧镜像是这道闸自己的失效模式,所以钉住它**能**与**不能**造成什么。

    两条腿读的是**同一次取数**,所以一张票不可能同时落进 open 与 closed 集 —— 陈旧镜像
    最多让反方向**晚一拍**(刚关的票还显示 open:只漏不误),或者在一张票**刚被重开**时给出
    一次假红。后者的代价是跑一次 ``scripts/refresh_ticket_mirror.sh``;换来的是这道闸在
    云端 CI 上也真的有效。这条用例钉的是「不会自相矛盾」这一半。
    """
    r = _repo(tmp_path, [_bug("qs-aaa", status="closed"), _bug("qs-bbb", status="open")])

    assert set(open_bug_tickets(root=r)).isdisjoint(closed_bug_tickets(root=r))


def test_the_shipped_standing_red_inventory_is_accurate() -> None:
    """随仓发布的存量名册:每一条都必须**此刻仍然**是一张 closed 票 + 一条仍在 XFAIL 的探针。

    与 ``test_the_shipped_allowlist_is_accurate`` 同形。名册的价值全在于它说的是真话;
    一条说不出口的条目会把整份名册变成噪声。
    """
    stale = [g.ticket for g in audit_probes(root=".") if g.kind == "stale-standing-red"]

    assert not stale, f"这些条目已经不成立,请从 LEGACY_CLOSED_STILL_RED 移除:{stale}"


def test_no_closed_bug_ticket_hides_a_still_red_probe() -> None:
    """本仓的真实状态:名册之外,没有任何一张 closed 缺陷票的探针还红着。

    与正方向的 ``test_no_new_bug_ticket_escapes_the_gate`` 一对:债务可见但不可增长。
    """
    gaps = [str(g) for g in audit_probes(root=".") if g.kind == "closed-still-red"]

    assert not gaps, _verdict("票已关闭而探针仍在 XFAIL(ADR-0012 / qs-1kwa)", gaps)


def test_the_standing_red_inventory_names_a_reason_for_every_entry() -> None:
    """名册的每一条都要带一句**读过关票理由之后**写下的分类。

    qs-1kwa 说得很清楚:拿起这张票的第一件事不是写闸,是逐张读关票理由分类 —— 因为今天
    「故意延后的红」与「关了但没修」在仓里长得一模一样。一条没有理由的条目等于没分类。
    """
    thin = [t for t, why in LEGACY_CLOSED_STILL_RED.items() if len(why.strip()) < 20]

    assert not thin, f"这些条目没有可读的分类理由:{thin}"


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
