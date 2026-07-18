"""mkdocs hook — 把 research/ 的原始研究报告作为一个常驻 section 渲染进文档站。

``research/*.md`` 是 alpha 流水线的 **per-run 自动产物**(每次重跑覆盖),所以我们**从不**把
副本提交进 ``docs/``——而是在构建时用 ``File.generated`` 把 committed 的 research 报告**动态
拉进站点**。单一真相源、routine 重跑后下次构建自动刷新、零陈旧副本。

纳入的是分析性**报告**(``*report*.md`` + 少数具名分析页),不含 ``BACKLOG.md`` 那种原始
跨轮记忆(太长且是工作笔记,canonical 结论已在"深度"策展)。加新报告 = research 目录里
出现一个匹配 glob 的文件,section 下次构建自动出现,无需改 nav。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mkdocs.structure.files import File

_ROOT = Path(__file__).resolve().parent.parent
_RESEARCH = _ROOT / "research"
_SECTION = "研究报告(原始产物·自动生成)"
# 具名分析页(非 *report* 命名)。低熵 scoreboard 重跑产物进 denylist,不进站。
_NAMED = ("alpha_zoo_cn.md", "macro_indicators.md")
_DENY = frozenset(
    {
        # 近重复的 staged scoreboard dump,信息已被 research-log / ideas / live catalog 覆盖
        "alpha_factory_report.md",
        "alpha2026_report.md",
    }
)
_BANNER = (
    "> ⚙️ **自动纳入页**:本页在构建时直接取自 `research/{name}`——alpha 研究流水线的 per-run\n"
    "> 原始产物,每次重跑会覆盖它。策展后的 canonical 结论见\n"
    "> [qlib 挖矿实验室与诚实结果全览](../deep/qlib-alpha-lab.md)。\n\n"
)


def _reports() -> list[Path]:
    found = {p for p in _RESEARCH.glob("*report*.md") if p.name not in _DENY}
    found |= {_RESEARCH / n for n in _NAMED}
    return sorted(p for p in found if p.exists() and p.name not in _DENY)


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
        "alpha 研究流水线的**原始产物报告**(每次重跑覆盖,构建时从 `research/` 直接纳入)。",
        "策展后的结论见 [qlib 挖矿实验室与诚实结果全览](../deep/qlib-alpha-lab.md)。\n",
    ]
    lines += [f"- [{p.stem}]({p.stem}.md)" for p in reports]
    files.append(File.generated(config, "research/index.md", content="\n".join(lines)))
    for p in reports:
        content = _BANNER.format(name=p.name) + p.read_text(encoding="utf-8")
        files.append(File.generated(config, _uri(p), content=content))
    return files
