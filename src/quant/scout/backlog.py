"""Scout → backlog 的自动落账通道。

洞见蒸馏后发现「缺数据 / 缺框架特性 / 值得试但现在做不了」时,把它变成
`research/backlog/<module>.md` 里一条格式统一、按标题幂等的条目——这是
「视频/论文/仓库 → 可执行研究」管线的第三个出口(前两个:直接 run_experiment、
post_insight 归档)。写入位置固定在「## Scout 洞见线索」小节(缺则建),
不碰文件其余内容,所以和人工编辑的条目天然共存。

**票据级来源标注**(2026-07 用户裁定):每条自动追加的条目正文里都带
``_ORIGIN_TAG``(「Scout 自动挖掘」),与同一份 backlog 里人工/session 讨论加
的票一眼可辨——Scout 未来不止视频(arXiv/GitHub/抖音同样走这条通道),条目
不会因为混在一起就分不清"这是机器挖出来的,还是人聊出来的"。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from loguru import logger

#: research/backlog/ 下允许自动追加的模块文件(README/只读历史除外)。
BACKLOG_MODULES: tuple[str, ...] = (
    "strategy-research",
    "data",
    "experiment",
    "risk",
    "portfolio",
    "deployment",
    "web",
)

_SECTION = "## Scout 洞见线索"
#: 票据级来源标注——嵌进每条 entry 正文,不依赖读者先看到小节标题才知道出处。
_ORIGIN_TAG = "Scout 自动挖掘"
_DEFAULT_ROOT = Path("research/backlog")


def append_backlog_entry(
    module: str,
    *,
    title: str,
    body: str,
    source: str,
    date: str,
    root: Path | None = None,
) -> Path:
    """Append one scout-sourced idea to ``research/backlog/<module>.md``.

    Idempotent by ``title`` within the file — re-running a digest never
    duplicates an entry. Returns the path written.
    """
    if module not in BACKLOG_MODULES:
        raise ValueError(f"unknown backlog module {module!r}; expected one of {BACKLOG_MODULES}")
    root = Path(root) if root is not None else _DEFAULT_ROOT
    path = root / f"{module}.md"
    text = path.read_text() if path.exists() else f"# {module} backlog\n"
    if title in text:
        return path  # already filed (by us or by hand) — never duplicate
    # 来源用代码路径形式而非 markdown 链接:backlog 文件会镜像进文档站(live/backlog/*),
    # research/ 文件不是站内页面,链接形式会挂 mkdocs --strict 关卡(CLAUDE.md 文档轮约定)。
    entry = f"- [ ] **{title}**({_ORIGIN_TAG} · {date},来源 `{source}`):{body}\n"
    if _SECTION in text:
        head, _, tail = text.partition(_SECTION)
        # insert right after the section header line, keeping everything below
        rest = tail.split("\n", 1)[1] if "\n" in tail else ""
        text = f"{head}{_SECTION}\n\n{entry}{rest.lstrip()}"
    else:
        if not text.endswith("\n"):
            text += "\n"
        text += f"\n{_SECTION}\n\n{entry}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


Runner = Callable[[list[str]], str]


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
        # 指向不可执行路径时绝不能原样返回:调用方会跳过 md 兜底、随后 subprocess
        # 才 FileNotFoundError——线索直接丢。降级走常规解析(解析不到则 md 兜底接住)。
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
    root: Path | None = None,
) -> str:
    """Scout 洞见 → beads ticket(2026-07-13 起的正门;md 通道降级为 bd 缺席时的兜底)。

    幂等按标题:同名票已存在则返回其 id、绝不重复建。``bd`` 不在 PATH 时回落
    :func:`append_backlog_entry`(正文标注"待迁"),绝不丢线索——cron/云沙箱可能没装 bd。
    """
    if module not in BACKLOG_MODULES:
        raise ValueError(f"unknown backlog module {module!r}; expected one of {BACKLOG_MODULES}")
    if runner is None:
        if _bd_executable() is None:
            path = append_backlog_entry(
                module,
                title=title,
                body=f"{body}(bd 不可用,经 legacy md 通道落账,待迁)",
                source=source,
                date=date,
                root=root,
            )
            return str(path)
        runner = _bd_runner
    existing = json.loads(runner(["list", "--json"]) or "[]")
    for row in existing:
        if row.get("title") == title:
            return str(row.get("id", ""))
    desc = (
        f"{body}\n\n来源: {source}({_ORIGIN_TAG} · {date})\n叙事档案: research/backlog/{module}.md"
    )
    return runner(
        [
            "create",
            title,
            "-p",
            "2",
            "-d",
            desc,
            "-l",
            f"module:{module},type:research",
        ]
    )
