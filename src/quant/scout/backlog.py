"""Scout → backlog 的自动落账通道。

洞见蒸馏后发现「缺数据 / 缺框架特性 / 值得试但现在做不了」时,把它变成
`research/backlog/<module>.md` 里一条格式统一、按标题幂等的条目——这是
「视频/论文 → 可执行研究」管线的第三个出口(前两个:直接 run_experiment、
post_insight 归档)。写入位置固定在「## Scout 视频线索」小节(缺则建),
不碰文件其余内容,所以和人工编辑的条目天然共存。
"""

from __future__ import annotations

from pathlib import Path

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

_SECTION = "## Scout 视频线索"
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
    entry = f"- [ ] **{title}**({date},来源 `{source}`):{body}\n"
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
