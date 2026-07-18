"""Scout → beads ticket 落账通道。

洞见蒸馏后发现「缺数据 / 缺框架特性 / 值得试但现在做不了」时,建成一张 beads
票——「视频/论文/仓库 → 可执行研究」管线的第三个出口(前两个:直接
``run_experiment``、``post_insight`` 归档)。

2026-07-18 起 **唯一通道是 bd**:``research/backlog/*.md`` 已退役并 gitignore,
不再做 markdown 兜底。云/cron 环境必须装 bd(见 ``qs-g2y`` / agent-ticket-workflow)。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from loguru import logger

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


Runner = Callable[[list[str]], str]


class BeadsUnavailableError(RuntimeError):
    """Raised when ``bd`` cannot be resolved — scout must not invent a second SoT."""


def _bd_executable() -> str | None:
    """Resolve bd in cloud-friendly order: BD_BIN, PATH, then ~/.local/bin/bd."""
    configured = os.environ.get("BD_BIN")
    if configured:
        found = shutil.which(configured)
        if found is not None:
            return found
        configured_path = Path(configured).expanduser()
        if configured_path.exists() and os.access(configured_path, os.X_OK):
            return str(configured_path)
        logger.warning(
            "backlog: BD_BIN={} 不存在或不可执行,回落 PATH/~/.local/bin 解析", configured
        )
    found = shutil.which("bd")
    if found is not None:
        return found
    home_bin = Path.home() / ".local" / "bin" / "bd"
    if home_bin.exists():
        return str(home_bin)
    return None


def _bd_runner(args: list[str]) -> str:
    bd = _bd_executable() or "bd"
    proc = subprocess.run([bd, *args], capture_output=True, text=True, check=True)
    return proc.stdout.strip()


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
    """
    if module not in BACKLOG_MODULES:
        raise ValueError(f"unknown backlog module {module!r}; expected one of {BACKLOG_MODULES}")
    if runner is None:
        if _bd_executable() is None:
            raise BeadsUnavailableError(
                "bd is not available; install beads and retry "
                "(open work SoT is beads only — research/backlog/*.md is retired)"
            )
        runner = _bd_runner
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
