"""mkdocs hook — 把 research/ 的原始研究报告作为一个常驻 section 渲染进文档站。

``research/*.md`` 是 alpha 流水线的 **per-run / 调研笔记**(部分会重跑覆盖),所以我们**从不**把
副本提交进 ``docs/``——而是在构建时用 ``File.generated`` 把 committed 的 research 报告**动态
拉进站点**。单一真相源、routine 重跑后下次构建自动刷新、零陈旧副本。

纳入:``research/*.md`` 全部分析页(除 denylist)。低熵 scoreboard 重跑 dump 与仓库元文件
进 denylist。加新报告 = 在 ``research/`` 落一个 ``.md``,section 下次构建自动出现。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mkdocs.structure.files import File

_ROOT = Path(__file__).resolve().parent.parent
_RESEARCH = _ROOT / "research"
_SECTION = "研究报告(原始产物·自动生成)"
# 元文件 + 近重复 staged scoreboard dump(信息已被 research-log / ideas / live catalog 覆盖)
_DENY = frozenset(
    {
        "README.md",
        "BACKLOG.md",
        "PRIORITIES.md",
        "SCOUT_INBOX.md",
        "alpha_factory_report.md",
        "alpha2026_report.md",
    }
)
_BANNER = (
    "> ⚙️ **自动纳入页**:本页在构建时直接取自 `research/{name}`——研究流水线的原始产物 /\n"
    "> 调研笔记,部分会在重跑时覆盖。策展后的 canonical 结论见\n"
    "> [qlib 挖矿实验室与诚实结果全览](../deep/qlib-alpha-lab.md) 与 [研究总账](../research-log.md)。\n\n"
)


def _reports() -> list[Path]:
    return sorted(p for p in _RESEARCH.glob("*.md") if p.name not in _DENY)


def _uri(p: Path) -> str:
    return f"research/{p.stem}.md"


def on_config(config: Any) -> Any:
    reports = _reports()
    if not reports:
        return config
    entries: list[dict[str, str]] = [{"总览": "research/index.md"}]
    entries += [{p.stem: _uri(p)} for p in reports]
    section = {_SECTION: entries}
    nav = config.get("nav")
    if isinstance(nav, list) and section not in nav:
        nav.append(section)
    return config


def on_files(files: Any, config: Any) -> Any:
    reports = _reports()
    if not reports:
        return files
    lines = [
        f"# {_SECTION}\n",
        "``research/`` 下的**原始研究报告 / 调研笔记**(构建时动态纳入,不在 ``docs/`` 留副本)。",
        "策展后的结论见 [qlib 挖矿实验室与诚实结果全览](../deep/qlib-alpha-lab.md) 与"
        " [研究总账](../research-log.md)。\n",
    ]
    lines += [f"- [{p.stem}]({p.stem}.md)" for p in reports]
    files.append(File.generated(config, "research/index.md", content="\n".join(lines)))
    for p in reports:
        body = p.read_text(encoding="utf-8")
        # Repo notes often link ``../docs/concepts/...``; on the site the page already
        # lives under ``research/``, so strip the extra ``docs/`` segment.
        body = body.replace("](../docs/", "](../")
        content = _BANNER.format(name=p.name) + body
        files.append(File.generated(config, _uri(p), content=content))
    return files
