"""mkdocs hook — 研究实况三页(因子目录快照 / Scout 洞见流 / BACKLOG),构建时自动生成。

与 ``research_reports.py`` 同款 ``File.generated`` 虚拟页模式:零磁盘副本、单一真相源。
CI 的 docs job 与 Cloudflare 部署跑的都是同一条 ``mkdocs build``,所以 main 上任何一次
推送(包括 cloud routine 每日直推的洞见归档)都会让文档站自动刷新这三页。

因子目录快照在构建环境里按可加载源如实生成(``alphas`` extra 缺失时 ta_cn/ta/tsfresh
进 skipped 提示,与 web 端点同一契约);全量交互表在 web 控制台 ``/reports/factor-zoo``。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mkdocs.structure.files import File

_ROOT = Path(__file__).resolve().parent.parent
_SECTION = "研究实况(构建时自动生成)"
_PAGES = {
    "因子目录快照": "live/factor-catalog.md",
    "Scout 洞见流": "live/insights.md",
    "Backlog(跨轮记忆原文)": "live/backlog.md",
}

_TIER_TITLES = {
    1: "tier 1 · 高价值(数据轴 / 容量角落 / 结构窗口)",
    2: "tier 2 · 次级信号(谁知道什么 / 执行层)",
    3: "tier 3 · 公式空间(存档,发表即衰减)",
}


def _cell(v: object, limit: int = 90) -> str:
    s = str(v if v is not None else "—").replace("|", "\\|").replace("\n", " ")
    return s[: limit - 1] + "…" if len(s) > limit else s


# ------------------------------------------------------------------ backlog


def _gen_backlog() -> str:
    src = _ROOT / "research" / "BACKLOG.md"
    if not src.exists():
        return "# Backlog\n\n(research/BACKLOG.md 不存在)\n"
    body = src.read_text(encoding="utf-8")
    # BACKLOG 里的相对链接是为 GitHub 阅读写的(../docs/...);站内本页在 live/ 下,
    # ../docs/ -> ../ 恰好落回 docs 根。
    body = body.replace("](../docs/", "](../")
    banner = (
        "> ⚙️ **自动纳入页**:本页在构建时直接取自 `research/BACKLOG.md`——跨轮记忆的\n"
        "> **原始工作笔记**(routine 与 agent 轮每轮回写),不是策展文档;读法先看各模块\n"
        "> 历史裁决再看 TODO。\n\n"
    )
    return banner + body


# ------------------------------------------------------------------ insights


def _gen_insights() -> str:
    root = _ROOT / "research" / "insights"
    lines = [
        "# Scout 洞见流\n",
        "> ⚙️ **自动纳入页**:构建时取自 `research/insights/`(cloud routine 每日 01:30 UTC",
        "> 直推 + agent 轮 curated)。分档 = 搜索预算定价,方法论编码于",
        "> `quant.scout.insights`;交互版在 web 控制台 `/reports/insights`。\n",
    ]
    files = sorted(root.glob("*.json"), reverse=True) if root.is_dir() else []
    if not files:
        lines.append("(尚无归档 —— 跑 `uv run quant insights` 生成当日洞见。)")
        return "\n".join(lines)
    for f in files:
        try:
            items = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        lines.append(f"\n## {f.stem}\n")
        by_tier: dict[int, list[dict[str, Any]]] = {1: [], 2: [], 3: []}
        for it in items:
            by_tier.setdefault(int(it.get("tier", 3)), []).append(it)
        for tier in (1, 2, 3):
            if not by_tier.get(tier):
                continue
            lines.append(f"### {_TIER_TITLES[tier]}\n")
            for it in by_tier[tier]:
                origin = it.get("origin", "")
                mark = "**[curated]**" if origin == "curated" else f"`{origin}`"
                title = _cell(it.get("title", ""), 200)
                src = str(it.get("source", ""))
                link = f"([来源]({src}))" if src.startswith("http") else f"(`{_cell(src, 60)}`)"
                lines.append(f"- {mark} **{title}** {link}")
                body = str(it.get("body", "")).strip()
                if body:
                    lines.append(f"  {_cell(body, 400)}")
        lines.append("")
    return "\n".join(lines)


# ------------------------------------------------------------------ factor catalog


def _gen_catalog() -> str:
    lines = [
        "# 因子目录快照\n",
        "> ⚙️ **自动纳入页**:实体优先读 `research/catalog/`(`research/export_catalog.py`",
        "> 在装齐 `alphas` extra 的主机上物化的持久化快照,文档站构建环境本身不需要装",
        "> `alphas` 也能看到全量九源);判决(状态/Sharpe)每次构建都对 committed ledger",
        "> **现读现 join**,不会因为快照是几天前生成的而显示过期结论。",
        "> 全量交互表(筛选/排序/CSV)在 web 控制台 `/reports/factor-zoo`;",
        "> 方法与九源接入见[统一因子目录](../deep/factor-catalog.md)。\n",
    ]
    try:
        import pandas as pd

        from quant.alpha.catalog import join_ledger_status, load_or_build_entries_table
        from quant.experiment.ledger import load_ledger

        research = _ROOT / "research"
        try:
            ledger = load_ledger(research / "ledger")
        except Exception:
            ledger = pd.DataFrame()
        seeds = [
            research / "alpha2026_candidates.json",
            *sorted(research.glob("alpha_seeds_*.json")),
        ]
        entities, skipped = load_or_build_entries_table(
            research / "catalog",
            candidates_path=seeds,
            qlib_path=research / "qlib_expressions.json",
            vault_root=research / "vault",
            ledger=ledger,
        )
        table = join_ledger_status(entities, ledger)
    except Exception as e:  # 构建环境缺依赖时页面降级,不炸整站
        lines.append(f"(本次构建环境无法生成快照:`{type(e).__name__}: {e}`)")
        return "\n".join(lines)

    from_snapshot = (research / "catalog" / "entries.csv").exists()
    tested = table[table["status"] != "untested"]
    lines.append(
        f"**全库 {len(table)}** · 已过闸 {len(tested)} · PASS {(table['status'] == 'PASS').sum()}"
        f"({'读自持久化快照 + 现读 ledger' if from_snapshot else '本次构建现算(无快照)'})\n"
    )
    if skipped:
        miss = " · ".join(f"`{k}`" for k in sorted(skipped))
        lines.append(
            f"> 未加载的源:{miss}"
            f"(快照生成主机缺 `alphas` extra;跑一次 `uv run python research/export_catalog.py`"
            f" 装齐后重新生成即可补全)\n"
        )

    lines.append("## 按来源\n\n| origin | 条数 |\n|---|---|")
    for origin, n in table["origin"].value_counts().items():
        lines.append(f"| {origin} | {n} |")

    lines.append("\n## 已过闸判决(按族最优 run,与记分板同口径)\n")
    lines.append("| id | 族 | 状态 | Sharpe | dsr_prob | tags |")
    lines.append("|---|---|---|---|---|---|")
    show = tested.sort_values(["status", "sharpe"], ascending=[True, False])
    for _, r in show.iterrows():
        sharpe = f"{r['sharpe']:+.2f}" if pd.notna(r["sharpe"]) else "—"
        dsr = f"{r['dsr_prob']:.2f}" if pd.notna(r["dsr_prob"]) else "—"
        lines.append(
            f"| {_cell(r['id'], 46)} | {_cell(r['family'], 24)} | {r['status']} "
            f"| {sharpe} | {dsr} | {_cell(r['tags'], 36)} |"
        )
    return "\n".join(lines)


# ------------------------------------------------------------------ mkdocs hooks


def on_config(config: Any) -> Any:
    section = {_SECTION: [{k: v} for k, v in _PAGES.items()]}
    nav = config.get("nav")
    if isinstance(nav, list) and section not in nav:
        nav.append(section)
    return config


def on_files(files: Any, config: Any) -> Any:
    files.append(File.generated(config, _PAGES["因子目录快照"], content=_gen_catalog()))
    files.append(File.generated(config, _PAGES["Scout 洞见流"], content=_gen_insights()))
    files.append(File.generated(config, _PAGES["Backlog(跨轮记忆原文)"], content=_gen_backlog()))
    return files
