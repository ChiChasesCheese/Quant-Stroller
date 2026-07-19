"""Scout 想法漏斗:raw idea 事件日志 → AI-agent 复审 → 带优先级 ticket / reject 归档。

设计见 ADR-0005。把原来"agent 手动蒸馏+落地"(CLAUDE.md 的 ③蒸馏④落地)固化成
一条**确定性轨道 + agent 判断**的管线,复用 ADR-0004 的事件日志/派生投影原则:

- **raw idea 事件日志(写模型)**:一条想法一个不可变文件 `<root>/raw/<idea_id>.json`,
  ``idea_id`` = content-hash(source + 自然键),**幂等 harvest**(同一篇论文再抓=同 id=跳过)。
  这修掉 :mod:`quant.scout.insights` 的 per-day 可变单文件(read-modify-write 写竞争)反模式。
- **triage 判决日志(写模型)**:一条想法一个不可变判决 `<root>/verdicts/<idea_id>.json`。
  reject 也留痕(看过、说不、为什么)——审计 + 防重复复审。
- **triage-queue(派生投影/读模型)**:raw 减 verdicts 的集合差 = "还没复审的想法"。
- **投影出口**:accept → bd ticket(用 agent 判定的 priority,不是硬编码 2;``idea_id``
  作 ``--external-ref`` 回溯到 raw 事件);reject/hold → 只留判决归档。

**Python 提供轨道 + 幂等动词,agent 提供判断**:harvest / triage-queue / apply-verdict
是确定性且可测的;中间"按 rubric 打分、定 priority、accept/reject"由(定时)agent 做。
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, cast

from loguru import logger

from quant.scout.backlog import (
    BACKLOG_MODULES,
    BeadsUnavailableError,
    Runner,
    _bd_executable,
    _bd_runner,
)
from quant.scout.insights import classify
from quant.scout.models import ArxivPaper, GitHubRepo, SocialPost, VideoItem

_DEFAULT_ROOT = Path("research/ideas")
_DECISIONS = ("accept", "reject", "hold")


def _idea_id(source: str, natural_key: str) -> str:
    """Content-hash id:同一来源+自然键恒定,与"何时抓到"无关 → 幂等 harvest。"""
    return hashlib.sha1(f"{source}:{natural_key}".encode()).hexdigest()[:12]


@dataclass(frozen=True, slots=True)
class RawIdea:
    """一条规范化的原始想法(跨 scout 源统一形状),raw 事件日志的记录单元。"""

    idea_id: str
    source: str  # "arxiv" | "github" | "video" | "xhs" | "x"
    title: str
    url: str
    summary: str
    bucket: str  # 六档启发式方法论桶(hint;真正归档由 agent 判决,不由关键词决定)
    harvested_at: str
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_arxiv(cls, paper: ArxivPaper, *, harvested_at: str = "") -> RawIdea:
        return cls(
            idea_id=_idea_id("arxiv", paper.arxiv_id),
            source="arxiv",
            title=paper.title,
            url=paper.url,
            summary=paper.summary,
            bucket=classify(paper.title, paper.summary),
            harvested_at=harvested_at,
            raw=paper.to_dict(),
        )

    @classmethod
    def from_repo(cls, repo: GitHubRepo, *, harvested_at: str = "") -> RawIdea:
        return cls(
            idea_id=_idea_id("github", repo.full_name),
            source="github",
            title=repo.full_name,
            url=repo.url,
            summary=repo.description,
            bucket=classify(repo.full_name, repo.description),
            harvested_at=harvested_at,
            raw=repo.to_dict(),
        )

    @classmethod
    def from_video(cls, video: VideoItem, *, harvested_at: str = "") -> RawIdea:
        return cls(
            idea_id=_idea_id("video", video.video_id),
            source="video",
            title=video.title,
            url=video.url,
            summary=video.description,
            bucket=classify(video.title, video.description),
            harvested_at=harvested_at,
            raw=video.to_dict(),
        )

    @classmethod
    def from_social(cls, post: SocialPost, *, harvested_at: str = "") -> RawIdea:
        return cls(
            idea_id=_idea_id(post.platform, post.post_id),
            source=post.platform,
            title=post.title or post.text[:80],
            url=post.url,
            summary=post.text,
            bucket=classify(post.title, post.text),
            harvested_at=harvested_at,
            raw=post.to_dict(),
        )


@dataclass(frozen=True, slots=True)
class Verdict:
    """agent 对一条想法的复审判决,triage 判决日志的记录单元。"""

    idea_id: str
    decision: str  # "accept" | "reject" | "hold"
    rationale: str
    priority: int | None = None  # 0-4(0 最高),accept 必填
    module: str | None = None  # backlog 模块,accept 必填
    title: str = ""  # ticket 标题(accept)
    reviewer: str = "agent"
    reviewed_at: str = ""
    ticket_id: str = ""  # accept 落 bd 后回填

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    """原子落盘(tmp + os.replace),镜像 ledger.record 的并行安全写。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
    os.replace(tmp, path)


def _read_json_object(path: Path) -> dict[str, Any] | None:
    """读一个应为 JSON object 的 sidecar;缺失或损坏(半截写入)一律返回 None。

    损坏视同缺席:reconcile 会重算并原子重写,历史上被截断 JSON 卡死的状态自愈。
    """
    if not path.exists():
        return None
    try:
        loaded = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        logger.warning("triage: sidecar {} 损坏/截断,视同缺席并重写", path)
        return None
    if not isinstance(loaded, dict):
        logger.warning("triage: sidecar {} 不是 JSON object,视同缺席并重写", path)
        return None
    return cast(dict[str, Any], loaded)


def _write_once_json(path: Path, payload: dict[str, Any]) -> dict[str, Any]:
    """Write a sidecar exactly once; if another run won, return the existing record.

    落盘走 :func:`_atomic_write_json`(tmp + os.replace)——裸 ``open("x")`` 半截
    崩溃会留下截断 JSON,把之后每次 reconcile 永久卡死。
    """
    existing = _read_json_object(path)
    if existing is not None:
        return existing
    _atomic_write_json(path, payload)
    return payload


def record_raw_idea(idea: RawIdea, *, root: Path | None = None) -> Path:
    """把一条想法追加进 raw 事件日志。**write-once**:已存在即不覆盖(不可变)。"""
    root = Path(root) if root is not None else _DEFAULT_ROOT
    path = root / "raw" / f"{idea.idea_id}.json"
    if path.exists():
        return path  # 一 idea 一不可变文件 —— 幂等,重抓不重复不覆盖
    _atomic_write_json(path, idea.to_dict())
    return path


def load_raw_ideas(*, root: Path | None = None) -> list[dict[str, Any]]:
    root = Path(root) if root is not None else _DEFAULT_ROOT
    raw_dir = root / "raw"
    if not raw_dir.exists():
        return []
    out = [json.loads(p.read_text()) for p in raw_dir.glob("*.json")]
    out.sort(key=lambda d: (str(d.get("harvested_at", "")), str(d.get("idea_id", ""))))
    return out


def record_verdict(verdict: Verdict, *, root: Path | None = None) -> Path:
    """把一条判决追加进 triage 判决日志。**write-once**:已判决即不覆盖。"""
    root = Path(root) if root is not None else _DEFAULT_ROOT
    path = root / "verdicts" / f"{verdict.idea_id}.json"
    if path.exists():
        return path
    _atomic_write_json(path, verdict.to_dict())
    return path


def load_verdicts(*, root: Path | None = None) -> dict[str, dict[str, Any]]:
    root = Path(root) if root is not None else _DEFAULT_ROOT
    v_dir = root / "verdicts"
    if not v_dir.exists():
        return {}
    out: dict[str, dict[str, Any]] = {}
    for p in v_dir.glob("*.json"):
        rec = json.loads(p.read_text())
        out[str(rec["idea_id"])] = rec
    return out


def triage_queue(*, root: Path | None = None) -> list[dict[str, Any]]:
    """派生投影:还没被复审的 raw 想法(raw 减 verdicts 的集合差)。给 agent 消费。"""
    seen = set(load_verdicts(root=root))
    return [idea for idea in load_raw_ideas(root=root) if str(idea["idea_id"]) not in seen]


def _triage_actor(verdict: Verdict) -> str:
    """Stable created_by for triage-filed tickets (overridable via BEADS_ACTOR)."""
    reviewer = (verdict.reviewer or "agent").strip() or "agent"
    return f"scout-triage:{reviewer}"


def _bd_create_args(verdict: Verdict, *, external_ref: str) -> list[str]:
    module = verdict.module
    if module not in BACKLOG_MODULES:
        raise ValueError(f"unknown backlog module {module!r}; expected one of {BACKLOG_MODULES}")
    if verdict.priority is None:
        raise ValueError("accept verdict must carry a priority (0-4)")
    desc = (
        f"{verdict.rationale}\n\n"
        f"来源: scout 自动挖掘 · raw idea {verdict.idea_id} · 复审 {verdict.reviewed_at}\n"
        f"module: {module}\n"
        f"reviewer: {verdict.reviewer}"
    )
    return [
        "create",
        verdict.title,
        "-p",
        str(verdict.priority),
        "-d",
        desc,
        "-l",
        f"module:{module},type:research,origin:scout",
        "--external-ref",
        external_ref,
    ]


def _bd_rows(runner: Runner) -> list[dict[str, Any]]:
    rows = json.loads(runner(["list", "--json"]) or "[]")
    if not isinstance(rows, list):
        raise ValueError("bd list --json must return a list")
    return [row for row in rows if isinstance(row, dict)]


def _external_refs(row: dict[str, Any]) -> set[str]:
    refs: set[str] = set()
    for key in ("external_ref", "externalRef", "external-ref"):
        value = row.get(key)
        if isinstance(value, str) and value:
            refs.add(value)
    for key in ("external_refs", "externalRefs"):
        value = row.get(key)
        if isinstance(value, list):
            refs.update(str(v) for v in value if v)
    return refs


def _matching_bd_id(
    rows: list[dict[str, Any]], *, title: str, external_refs: set[str]
) -> str | None:
    for row in rows:
        row_id = row.get("id")
        if not row_id:
            continue
        if row.get("title") == title:
            return str(row_id)
        if _external_refs(row) & external_refs:
            return str(row_id)
    return None


def _verdict_from_record(record: dict[str, Any]) -> Verdict:
    priority_raw = record.get("priority")
    priority = int(priority_raw) if priority_raw is not None else None
    module_raw = record.get("module")
    module = str(module_raw) if module_raw is not None else None
    return Verdict(
        idea_id=str(record.get("idea_id", "")),
        decision=str(record.get("decision", "")),
        rationale=str(record.get("rationale", "")),
        priority=priority,
        module=module,
        title=str(record.get("title", "")),
        reviewer=str(record.get("reviewer", "agent")),
        reviewed_at=str(record.get("reviewed_at", "")),
        ticket_id=str(record.get("ticket_id", "")),
    )


def _file_bd_ticket(verdict: Verdict, *, root: Path | None, runner: Runner | None) -> str:
    """accept 判决 → beads ticket。priority 来自 verdict;idea_id 作 external-ref 回溯。

    幂等按标题(镜像 :func:`quant.scout.backlog.file_ticket`);``bd`` 缺席时抛
    :class:`BeadsUnavailableError`(md 通道已退役)。
    """
    del root  # reserved for future local fixtures; tickets go to beads only
    module = verdict.module
    if module not in BACKLOG_MODULES:
        raise ValueError(f"unknown backlog module {module!r}; expected one of {BACKLOG_MODULES}")
    if verdict.priority is None:
        raise ValueError("accept verdict must carry a priority (0-4)")
    if runner is None:
        if _bd_executable() is None:
            raise BeadsUnavailableError(
                "bd is not available; install beads and retry "
                "(open work SoT is beads only — research/backlog/*.md is retired)"
            )

        def _default_runner(args: list[str]) -> str:
            return _bd_runner(args, actor=_triage_actor(verdict))

        runner = _default_runner
    existing = _bd_rows(runner)
    for row in existing:
        if row.get("title") == verdict.title:
            return str(row.get("id", ""))
    return runner(_bd_create_args(verdict, external_ref=verdict.idea_id))


def reconcile_md_fallbacks(
    *,
    root: Path | None = None,
    runner: Runner | None = None,
) -> list[dict[str, Any]]:
    """Backfill accept verdicts that fell through to legacy ``*.md`` backlog files.

    Verdict files remain write-once. Each backfilled mapping is recorded under
    ``<root>/reconcile/<idea_id>.json`` so repeated runs do not edit verdicts or
    create duplicate beads tickets.
    """
    root_path = Path(root) if root is not None else _DEFAULT_ROOT
    if runner is None:
        if _bd_executable() is None:
            raise FileNotFoundError("bd is not available; cannot reconcile md fallbacks")

        def _default_runner(args: list[str]) -> str:
            # list/create share one runner; create gets actor from BEADS_ACTOR or scout-triage
            return _bd_runner(args, actor="scout-triage:reconcile")

        runner = _default_runner

    verdicts = load_verdicts(root=root_path)
    fallback_records = [
        record
        for _, record in sorted(verdicts.items())
        if record.get("decision") == "accept" and str(record.get("ticket_id", "")).endswith(".md")
    ]
    if not fallback_records:
        return []

    existing = _bd_rows(runner)
    reconciled: list[dict[str, Any]] = []
    for record in fallback_records:
        verdict = _verdict_from_record(record)
        sidecar = root_path / "reconcile" / f"{verdict.idea_id}.json"
        sidecar_record = _read_json_object(sidecar)  # 损坏的 sidecar 视同缺席,走重算+重写
        if sidecar_record is not None:
            reconciled.append(sidecar_record)
            continue

        external_ref = f"idea:{verdict.idea_id}"
        bd_ticket_id = _matching_bd_id(
            existing,
            title=verdict.title,
            external_refs={external_ref, verdict.idea_id},
        )
        if bd_ticket_id is None:
            bd_ticket_id = runner(_bd_create_args(verdict, external_ref=external_ref))
            existing.append(
                {
                    "id": bd_ticket_id,
                    "title": verdict.title,
                    "external_ref": external_ref,
                }
            )

        mapping = {
            "idea_id": verdict.idea_id,
            "md_ticket_id": verdict.ticket_id,
            "bd_ticket_id": bd_ticket_id,
            "title": verdict.title,
            "module": verdict.module,
            "priority": verdict.priority,
            "external_ref": external_ref,
        }
        reconciled.append(_write_once_json(sidecar, mapping))
    return reconciled


def apply_verdict(
    verdict: Verdict,
    *,
    root: Path | None = None,
    runner: Runner | None = None,
) -> str:
    """记录判决并投影出口:accept→bd ticket;reject/hold→只留判决归档。

    幂等:同一 idea 只判一次——已判决则直接返回其 ticket_id,不重复建票。
    返回 ticket id(accept)或 ""(reject/hold)。

    契约(fail loud,别静默吞票):``decision`` 必须是 accept|reject|hold —— 拼错的
    decision 若被当成"非 accept"静默归档,会把一个该建票的想法悄悄丢掉;accept 必带
    非空 title(priority / module 由 :func:`_file_bd_ticket` 校验)。
    """
    if verdict.decision not in _DECISIONS:
        raise ValueError(f"unknown decision {verdict.decision!r}; expected one of {_DECISIONS}")
    if verdict.decision == "accept" and not verdict.title.strip():
        raise ValueError("accept verdict must carry a non-empty title")
    existing = load_verdicts(root=root)
    if verdict.idea_id in existing:
        return str(existing[verdict.idea_id].get("ticket_id", ""))
    ticket_id = ""
    if verdict.decision == "accept":
        ticket_id = _file_bd_ticket(verdict, root=root, runner=runner)
    record_verdict(replace(verdict, ticket_id=ticket_id), root=root)
    return ticket_id
