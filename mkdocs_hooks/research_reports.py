"""mkdocs hook -- render the raw research reports under research/ into the docs site as a
standing section.

``research/*.md`` are the alpha pipeline's **per-run / research notes** (some get overwritten on
re-run), so we **never** commit copies into ``docs/``. Instead, at build time ``File.generated``
**pulls the committed research reports into the site dynamically**: single source of truth, the
next build after a routine re-run refreshes automatically, no stale copies.

Included: all analysis pages in ``research/*.md`` (except the denylist). Low-entropy scoreboard
re-run dumps and repo meta files go in the denylist. Adding a new report = dropping a ``.md``
into ``research/``; the section picks it up on the next build.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mkdocs.structure.files import File

_ROOT = Path(__file__).resolve().parent.parent
_RESEARCH = _ROOT / "research"
_SECTION = "研究报告(原始产物·自动生成)"
# Meta files + near-duplicate staged scoreboard dumps (the information is already covered by
# research-log / ideas / the live catalog)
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
    "> **自动纳入页**(勿手改表体):构建时取自 `research/{name}`——流水线原始产物/调研笔记,\n"
    "> 部分会在重跑时覆盖。策展结论见 [研究总账](../research-log.md) ·\n"
    "> [qlib 挖矿实验室](../deep/qlib-alpha-lab.md) · [想法库](../ideas/index.md)。\n"
    ">\n"
    "> **怎么读:** 先看页首假设与样本窗,再对 ledger/`run_experiment` 判决;与 ideas 页冲突时以\n"
    "> ledger + 研究总账为准。英文段落多为历史笔记原文,不在本 hook 里重写。\n\n"
)

_FOOTER = (
    "\n\n## 相关页面\n\n"
    "| 方向 | 页面 |\n"
    "|---|---|\n"
    "| 上游 | [研究报告总览](index.md) · [研究总账](../research-log.md) |\n"
    "| 下游 | [想法库](../ideas/index.md) · [跑一个实验](../guides/run-an-experiment.md) |\n"
    "| 同域 | [因子目录快照](../live/factor-catalog.md) · [策略家族](../reference/strategy-families.md) |\n"
    "| deep | [qlib 挖矿实验室](../deep/qlib-alpha-lab.md) · [公开 alpha 库](../reference/public-alpha-libraries.md) |\n"
    "\n"
    "## 深入阅读 / 学习 / 拓展\n\n"
    "- **站内:** [为什么回测会撒谎](../concepts/why-backtests-lie.md) · [多重检验](../concepts/multiple-testing.md)\n"
    "- **源码:** [`experiment/harness.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/harness.py) · `research/ledger/`\n"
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
        "> **自动纳入索引。** `research/*.md` 是 per-run / 调研笔记(构建时动态挂载,不在"
        " `docs/` 留副本)。策展结论以 [研究总账](../research-log.md) 与 [想法库](../ideas/index.md)"
        " 为准;本列表含原始英文笔记——读数字前先核对 ledger。\n",
        "",
        "## 报告列表\n",
    ]
    lines += [f"- [{p.stem}]({p.stem}.md)" for p in reports]
    lines += [
        "",
        "## 相关页面",
        "",
        "| 方向 | 页面 |",
        "|---|---|",
        "| 上游 | [0 · 研究总览](../quant/index.md) · [研究总账](../research-log.md) |",
        "| 下游 | [想法库](../ideas/index.md) · [里程碑](../milestones/index.md) |",
        "| 实况 | [因子目录快照](../live/factor-catalog.md) · [票据看板](../live/backlog/tickets.md) |",
        "",
        "## 深入阅读 / 学习 / 拓展",
        "",
        "- **站内:** [公开 alpha 库](../reference/public-alpha-libraries.md) · [能力速查](../reference/capabilities.md)",
        "- **源码:** `research/` · [`experiment/ledger.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/ledger.py)",
        "",
    ]
    files.append(File.generated(config, "research/index.md", content="\n".join(lines)))
    for p in reports:
        body = p.read_text(encoding="utf-8")
        # Repo notes often link ``../docs/concepts/...``; on the site the page already
        # lives under ``research/``, so strip the extra ``docs/`` segment.
        body = body.replace("](../docs/", "](../")
        content = _BANNER.format(name=p.name) + body + _FOOTER
        files.append(File.generated(config, _uri(p), content=content))
    return files
