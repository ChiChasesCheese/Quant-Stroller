"""Scout → beads ticket 落账通道。

洞见蒸馏后发现「缺数据 / 缺框架特性 / 值得试但现在做不了」时,建成一张 beads
票——「视频/论文/仓库 → 可执行研究」管线的第三个出口(前两个:直接
``run_experiment``、``post_insight`` 归档)。

2026-07-18 起 **唯一通道是 bd**:``research/backlog/*.md`` 已退役并 gitignore,
不再做 markdown 兜底。云/cron 环境必须装 bd(见 ``qs-g2y`` / agent-ticket-workflow)。
"""

from __future__ import annotations

import json
from collections.abc import Callable

from quant.core.bd_cli import bd_executable, run_bd

#: beads ``module:<名>`` label 允许值(与历史模块名对齐,便于过滤)。
BACKLOG_MODULES: tuple[str, ...] = (
    "strategy-research",
    "data",
    "experiment",
    "risk",
    "portfolio",
    "deployment",
    "web",
)

_ORIGIN_TAG = "Scout 自动挖掘"

#: 建票路径默认 actor(写入 bd ``created_by``)。可被 ``BEADS_ACTOR`` / ``BD_ACTOR`` 覆盖。
#: 见 ``docs/agents/issue-tracker.md`` § Agent identity。
DEFAULT_SCOUT_ACTOR = "scout-harvest"


Runner = Callable[[list[str]], str]


class BeadsUnavailableError(RuntimeError):
    """Raised when ``bd`` cannot be resolved — scout must not invent a second SoT."""


# Private aliases kept for triage / tests that import from this module.
_bd_executable = bd_executable


def _bd_runner(args: list[str], *, actor: str | None = None) -> str:
    """Run ``bd`` with optional ``--actor`` for stable ``created_by`` attribution."""
    return run_bd(args, actor=actor)


def file_ticket(
    module: str,
    *,
    title: str,
    body: str,
    source: str,
    date: str,
    runner: Runner | None = None,
) -> str:
    """Scout 洞见 → beads ticket(唯一落账通道)。

    幂等按标题:同名票已存在则返回其 id、绝不重复建。``bd`` 不在 PATH 时抛
    :class:`BeadsUnavailableError`(不再写 markdown)。

    默认 ``--actor scout-harvest``(可用 ``BEADS_ACTOR`` 覆盖),保证云 session 不会把
    ``created_by`` 写成模糊的 ``Cursor Agent``。
    """
    if module not in BACKLOG_MODULES:
        raise ValueError(f"unknown backlog module {module!r}; expected one of {BACKLOG_MODULES}")
    if runner is None:
        if bd_executable() is None:
            raise BeadsUnavailableError(
                "bd is not available; install beads and retry "
                "(open work SoT is beads only — research/backlog/*.md is retired)"
            )

        def _default_runner(args: list[str]) -> str:
            return run_bd(args, actor=DEFAULT_SCOUT_ACTOR)

        runner = _default_runner
    existing = json.loads(runner(["list", "--json"]) or "[]")
    for row in existing:
        if row.get("title") == title:
            return str(row.get("id", ""))
    desc = f"{body}\n\n来源: {source}({_ORIGIN_TAG} · {date})\nmodule: {module}"
    return runner(
        [
            "create",
            title,
            "-p",
            "2",
            "-d",
            desc,
            "-l",
            f"module:{module},type:research,origin:scout",
        ]
    )
