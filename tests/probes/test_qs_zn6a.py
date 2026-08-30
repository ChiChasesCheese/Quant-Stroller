"""scout 判决声称的票号无人核对,accept 于是可以静默蒸发(qs-zn6a)。

`research/ideas/verdicts/*.json` 是 scout triage 的 committed 判决记录。一条
``decision == "accept"`` 的判决意味着「评审已通过,这个方向该进待办」,而它的
``ticket_id`` 字段就是那次建票的凭据。

**没有任何东西检查过这个凭据。** 2026-08-09 的普查(121 份判决 vs `bd list --all` 425 票):

* 14 条 accept 判决里,指向一张活票的是 **0** 条;
* **9** 条记了票号,而那些票号在 dolt 与 git 镜像里都不存在 —— 它们建在一个已丢失的云端
  bd workspace 里;
* **4** 条 ``ticket_id`` 是空的 —— 建票那一步静默失败了,没有任何告警;
* 另有 2 条 hold 的正文写明「本属 accept」、唯一阻塞是当时 session 的 bd 工作区不可写,
  并明确请求「需要 bd 工作区就绪的 session 读取本 verdict 并转为真实 accept」——
  这条请求从 2026-08-01 挂到 08-09 没人执行,因为没有任何机制去读它。

净效果:14 条已过评审的研究方向对 ``bd ready`` 完全不可见,其中三条是 P1。

supervisor 已从判决文件**重建了内容**(14 张 ``scout-restored`` 票),但**没有重建链接**:
判决文件里记的仍然是那些不存在的旧票号。所以这条探针今天依旧红 —— 它量的是
「判决 → 票」这条引用是否可信,而不是「这些想法有没有人记得」。

判据是**引用完整性**,不是「必须有票」:一条 accept 判决要么指向一张真实存在的票,
要么显式记下建票失败与原因。今天这两种坏情况都表现为「安静」。

探针不联网、不依赖开发者本机有 bd:有 ``bd`` 就直读,没有就退回 committed 镜像
``research/backlog/tickets.jsonl``(与 ``mkdocs_hooks/live_research.py`` 同一套双路径,
云端构建没有 bd)。镜像是 committed 的,所以「两条路径都拿不到」在一个完好的 checkout 里
不该发生 —— 真发生了就 **失败**,不 skip。(第一版这里写的是 ``pytest.skip()``,被
``test_every_probe_in_the_repo_is_free_of_silent_skips`` 当场抓住:一条能判定「我今天跑不了」
的探针,就是一条不需要任何人签字的永久豁免。闸是对的,已改。)
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
VERDICTS = REPO / "research" / "ideas" / "verdicts"
MIRROR = REPO / "research" / "backlog" / "tickets.jsonl"

#: 判决里的 ticket_id 存的是 bd CLI 的**整段 stdout**(含 "Install the beads plugin" 提示),
#: 不是票号,所以取号只能靠正则 —— 这本身就是 qs-zn6a 记的第一条缺陷。
_ID_RE = re.compile(r"\b(qs-[a-z0-9]+(?:\.\d+)?)\b")


def _accept_verdicts() -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    for path in sorted(VERDICTS.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if data.get("decision") == "accept":
            data["_path"] = path.name
            out.append(data)
    return out


def _declared_ticket(verdict: dict[str, object]) -> str | None:
    raw = verdict.get("ticket_id")
    if not isinstance(raw, str):
        return None
    m = _ID_RE.search(raw)
    return m.group(1) if m else None


def _known_ticket_ids() -> set[str]:
    """活 bd 优先,否则 committed 镜像;两者都读不到才返回空集,由调用方**断言失败**。"""
    try:
        proc = subprocess.run(
            ["bd", "list", "--all", "--json"],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=REPO,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            payload = json.loads(proc.stdout)
            rows = payload if isinstance(payload, list) else payload.get("issues", [])
            ids = {str(r["id"]) for r in rows if isinstance(r, dict) and r.get("id")}
            if ids:
                return ids
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        pass
    if MIRROR.exists():
        ids = set()
        for line in MIRROR.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if row.get("id"):
                ids.add(str(row["id"]))
        return ids
    return set()


def _dangling() -> list[str]:
    known = _known_ticket_ids()
    assert known, (
        f"既读不到活 bd 也读不到 committed 镜像 {MIRROR.relative_to(REPO)} —— "
        "镜像是仓里的文件,读不到说明 checkout 坏了或路径改了,这要响不要静默放行"
    )
    bad: list[str] = []
    for v in _accept_verdicts():
        declared = _declared_ticket(v)
        if declared is None:
            bad.append(f"{v['_path']}: accept 但未记票号")
        elif declared not in known:
            bad.append(f"{v['_path']}: 票号 {declared} 不存在")
    return bad


@pytest.mark.xfail(
    strict=True,
    reason="qs-zn6a: 14 条 accept 判决,0 条指向活票(9 条票号已蒸发 / 4 条从未记号)",
)
def test_every_accepted_idea_points_at_a_ticket_that_exists() -> None:
    """核心契约:一条 committed 的 accept 判决必须能被兑现成一张真实存在的票。

    这是「声明与记录必须对得上」的同一族闸,与
    ``tests/architecture/test_every_bug_claim_has_a_probe.py`` 同型 —— 后者今天就抓住了
    两张缺探针的新 bug 票,证明这类闸有效。
    """
    assert _dangling() == []


def test_there_are_accept_verdicts_to_check_positive_control() -> None:
    """阳性对照一:钉住语料本身 —— 红不是因为「一条 accept 都没有所以断言空过」。

    没有这一条,上面那条 xfail 万一因为 glob 路径写错而收集到 0 份判决,也会「红得很像真的」。
    """
    accepts = _accept_verdicts()

    assert len(accepts) >= 10, f"只找到 {len(accepts)} 条 accept 判决,语料像是没读到"


def test_the_reject_verdicts_are_not_swept_in_positive_control() -> None:
    """阳性对照二:判据只管 accept。

    102 条 reject 判决**本来就不该**有票(拒了就不建票),若把它们也算进来,
    这条探针会永远红、修好也红 —— 那种探针没有收尾压力,等于没有。
    """
    rejects = [
        p
        for p in sorted(VERDICTS.glob("*.json"))
        if json.loads(p.read_text(encoding="utf-8")).get("decision") == "reject"
    ]
    dangling_paths = {line.split(":", 1)[0] for line in _dangling()}

    assert len(rejects) > 50, "reject 语料太少,对照没有意义"
    assert not (dangling_paths & {p.name for p in rejects})


def test_a_verdict_naming_a_real_ticket_is_accepted_positive_control() -> None:
    """阳性对照三:判据必须**能答对** —— 指向真实票号的判决不许被报成 dangling。

    一个把所有判决都判 dangling 的检测器和没有检测器是一回事。用仓里确定存在的一张票
    (本探针自己的票 qs-zn6a)构造一条合成判决喂给同一段取号逻辑。
    """
    known = _known_ticket_ids()
    assert known, "读不到任何票据来源 —— 见 _dangling() 里同一条断言"
    real = next(iter(sorted(known)))
    synthetic = {
        "decision": "accept",
        "ticket_id": f"✓ Created issue: {real} — 某个想法\n  Tip: ...",
    }

    assert _declared_ticket(synthetic) == real
    assert _declared_ticket(synthetic) in known
