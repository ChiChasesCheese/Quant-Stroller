"""mkdocs hook — 研究实况三页(因子目录快照 / Scout 洞见流 / BACKLOG),构建时自动生成。

与 ``research_reports.py`` 同款 ``File.generated`` 虚拟页模式:零磁盘副本、单一真相源。
CI 的 docs job 与 Cloudflare 部署跑的都是同一条 ``mkdocs build``,所以 main 上任何一次
推送(包括 cloud routine 每日直推的洞见归档)都会让文档站自动刷新这三页。

因子目录快照在构建环境里按可加载源如实生成(``alphas`` extra 缺失时 ta_cn/ta/tsfresh
进 skipped 提示,与 web 端点同一契约);全量交互表在 web 控制台 ``/reports/factor-zoo``。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from mkdocs.structure.files import File

_ROOT = Path(__file__).resolve().parent.parent
_SECTION = "研究实况(构建时自动生成)"
_FLAT_PAGES = {
    "因子目录快照": "live/factor-catalog.md",
    "Scout 洞见流": "live/insights.md",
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

# 2026-07-09 起 research/BACKLOG.md 是索引,正文按模块拆到 research/backlog/*.md
# (研究选题 vs 工程 backlog vs 只读历史三类,见 research/backlog/README.md)。每个源
# 文件在文档站里各自成页(live/backlog/<name>.md)——之前拼成一个合并页时,单页太长、
# 且深链(比如从别处指向某个模块)只能落到页面中部一个 slugify 未必稳定的锚点;拆成
# 独立 nav 条目后既能直接分享/收藏某个模块的 URL,也不需要处理去重锚点。
_BACKLOG_MODULE_ORDER = (
    "PRIORITIES",
    "strategy-research",
    "deployment",
    "risk",
    "data",
    "experiment",
    "web",
    "portfolio",
    "done-and-rejected",
    "archive",
)
_BACKLOG_TITLES = {
    "index": "总览 + 关键教训",
    "module-index": "模块索引(去哪找什么)",
    "PRIORITIES": "迁移基线快照(2026-07-13,已迁 beads)",
    "strategy-research": "策略研究选题",
    "deployment": "部署线工程",
    "risk": "风险层工程",
    "data": "数据层工程",
    "experiment": "实验/回测框架工程",
    "web": "应用/前端工程",
    "portfolio": "组合构造工程",
    "done-and-rejected": "已完成/已否决(历史)",
    "archive": "模块化重组前存档(历史)",
}
# research/BACKLOG.md -> index.md,research/backlog/README.md -> module-index.md
# (两个文件都叫索引但職责不同,拆站内页时用不撞名的文件名)。
_BACKLOG_NAV_ORDER = ("index", "module-index", *_BACKLOG_MODULE_ORDER)

# 源文件互相用相对路径引用彼此(`backlog/data.md`、`../BACKLOG.md`、裸 `README.md` 等)。
# 拆成独立页后它们全部落在同一个 live/backlog/ 目录下,所以只需把文件名部分改写成对应
# 的站内页名,前缀(`../`/`backlog/`/无前缀)统一丢弃即可变成合法的同目录站内链接。
_BACKLOG_INTERNAL_NAMES = "|".join(("README", "BACKLOG", *_BACKLOG_MODULE_ORDER))
_BACKLOG_INTERNAL_LINK = re.compile(
    rf"(\[[^\]]+\]\()(?:\.\./|backlog/)*({_BACKLOG_INTERNAL_NAMES})\.md(#[^)]*)?\)"
)
_BACKLOG_RENAME = {"BACKLOG": "index", "README": "module-index"}


def _rewrite_internal_backlog_links(body: str) -> str:
    def _replace(m: re.Match[str]) -> str:
        prefix, name, frag = m.group(1), m.group(2), m.group(3) or ""
        return f"{prefix}{_BACKLOG_RENAME.get(name, name)}.md{frag})"

    body = _BACKLOG_INTERNAL_LINK.sub(_replace, body)
    # research/backlog/*.md 比 research/BACKLOG.md 深一层,指回 docs/ 页面用 ../../docs/;
    # 新落点 live/backlog/<name>.md 深度相同(2 级),丢掉中间的 docs/ 段即可。
    return body.replace("](../../docs/", "](../../")


_BACKLOG_PAGE_NOTE = (
    "> ⚙️ **自动纳入页**:本页构建时逐字节同步自仓库源文件——跨轮记忆的**原始工作笔记**"
    "(routine 与 agent 轮每轮回写),不是策展文档。改动请去改源文件,不要改这里。\n\n"
)


def _gen_backlog_pages() -> dict[str, str]:
    backlog_dir = _ROOT / "research" / "backlog"
    sources = {
        "index": _ROOT / "research" / "BACKLOG.md",
        "module-index": backlog_dir / "README.md",
        **{name: backlog_dir / f"{name}.md" for name in _BACKLOG_MODULE_ORDER},
    }
    pages: dict[str, str] = {}
    for name, path in sources.items():
        if not path.exists():
            if name == "index":
                pages[name] = "# Backlog\n\n(research/BACKLOG.md 不存在)\n"
            continue
        body = _rewrite_internal_backlog_links(path.read_text(encoding="utf-8"))
        pages[name] = _BACKLOG_PAGE_NOTE + body
    return pages


# ------------------------------------------------------------------ tickets(beads 镜像)

_TICKETS_STATUS_ORDER = ("in_progress", "blocked", "open", "closed")
_TICKETS_PRIO = {0: "P0", 1: "P1", 2: "P2", 3: "P3", 4: "P4"}


def _tickets_git_date(path: Path) -> str:
    import subprocess

    try:
        out = subprocess.run(
            ["git", "log", "-1", "--format=%cs", "--", str(path)],
            capture_output=True,
            text=True,
            cwd=_ROOT,
            check=True,
        ).stdout.strip()
        return out or "未知"
    except Exception:
        return "未知"


def _gen_tickets() -> str:
    path = _ROOT / "research" / "backlog" / "tickets.jsonl"
    lines = [
        "# 票据看板快照(自动)\n",
        "> ⚙️ **自动纳入页**:构建时渲染自 committed 审计镜像 `research/backlog/tickets.jsonl`",
        "> (session 收工纪律随手 `bd export` 刷新,见 CLAUDE.md「Backlog 票据系统」)。",
        "> **实时事实源是 `bd ready`** —— 本页是文档站上的只读快照,新鲜度以镜像提交日为准;",
        "> 本地看板:仓库目录 `npx beads-ui start`。\n",
    ]
    if not path.exists():
        lines.append(
            "(尚无镜像 —— 任一装了 bd 的 session 跑 `bd export > research/backlog/tickets.jsonl`。)"
        )
        return "\n".join(lines)
    rows = [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    by_id = {r["id"]: r for r in rows}

    def _is_blocked(r: dict[str, Any]) -> bool:
        return any(
            by_id.get(d.get("depends_on_id"), {}).get("status") != "closed"
            for d in r.get("dependencies", [])
            if d.get("type") == "blocks"
        )

    open_rows = [r for r in rows if r.get("status") != "closed"]
    wip = [r for r in open_rows if r.get("status") == "in_progress"]
    blocked = [r for r in open_rows if r.get("status") != "in_progress" and _is_blocked(r)]
    ready = [r for r in open_rows if r not in wip and r not in blocked]
    closed = sorted(
        (r for r in rows if r.get("status") == "closed"),
        key=lambda r: str(r.get("updated_at", "")),
        reverse=True,
    )
    lines.append(
        f"镜像提交日:**{_tickets_git_date(path)}** · 开放 **{len(open_rows)}**"
        f"(ready {len(ready)} / in-progress {len(wip)} / blocked {len(blocked)})"
        f" · 已关 {len(closed)}\n"
    )

    def _table(title: str, subset: list[dict[str, Any]], extra: str = "") -> None:
        if not subset:
            return
        lines.append(f"## {title}\n")
        lines.append("| 票 | 标题 | 级 | 认领 | 模块 |")
        lines.append("|---|---|---|---|---|")
        for r in sorted(subset, key=lambda r: (int(r.get("priority", 9)), str(r.get("id")))):
            labels = ",".join(
                lb.removeprefix("module:") for lb in r.get("labels", []) if lb.startswith("module:")
            )
            dep = ""
            if extra == "deps":
                parents = [
                    d.get("depends_on_id")
                    for d in r.get("dependencies", [])
                    if d.get("type") == "blocks"
                ]
                dep = f" ← {'、'.join(str(x) for x in parents)}" if parents else ""
            lines.append(
                f"| `{r['id']}` | {_cell(r.get('title'), 60)}{dep} "
                f"| {_TICKETS_PRIO.get(int(r.get('priority', 9)), '—')} "
                f"| {_cell(r.get('assignee') or '—', 16)} | {_cell(labels or '—', 24)} |"
            )
        lines.append("")

    _table("进行中(claimed)", wip)
    _table("Ready(无阻塞可认领)", ready)
    _table("Blocked(等依赖)", blocked, extra="deps")
    _table("最近关闭(最新 10)", closed[:10])
    return "\n".join(lines)


# ------------------------------------------------------------------ insights


def _gen_insights() -> str:
    root = _ROOT / "research" / "insights"
    lines = [
        "# Scout 洞见流\n",
        "> ⚙️ **自动纳入页**:构建时取自 `research/insights/`(cloud routine 每日 01:30 UTC",
        "> 直推 + agent 轮 curated)。分档 = 搜索预算定价,方法论编码于",
        "> `quant.scout.insights`;交互版在 web 控制台 `/reports/insights`。\n",
    ]
    try:
        from quant.scout.insights import load_insights

        df = load_insights(root=root)
    except Exception:
        df = None
    if df is None or df.empty:
        lines.append("(尚无归档 —— 跑 `uv run quant insights` 生成当日洞见。)")
        return "\n".join(lines)
    for day in sorted((str(d) for d in df["date"].dropna().unique()), reverse=True):
        items = df[df["date"] == day].sort_values("tier").to_dict("records")
        lines.append(f"\n## {day}\n")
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


# 文档站只展示高信息熵实体:ledger 判决 + scouted/vault。
# generator/qlib/tsfresh/ta/alpha101/191 是 battery 原料或公开 zoo 归档,
# 全表在 web `/reports/factor-zoo`,不在 textbook 站刷两千行未测垃圾。
_DOCS_SURFACE_ORIGINS = frozenset({"scouted", "vault", "ledger"})


def _gen_catalog() -> str:
    lines = [
        "# 因子目录快照(研究面)\n",
        "> ⚙️ **自动纳入页**:实体优先读 `research/catalog/`;判决每次构建对 committed ledger",
        "> **现读现 join**。本页**只列研究面**(scouted / vault / ledger 已过闸)——",
        "> generator 窗口网格、qlib/tsfresh/ta/Alpha101·191 等是 battery 原料或公开 zoo,",
        "> 不是可部署 alpha 清单。全量交互表在 web `/reports/factor-zoo`;",
        "> 方法见[统一因子目录](../deep/factor-catalog.md)·公开库归档见",
        "> [公开 alpha 因子库](../reference/public-alpha-libraries.md)。\n",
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
    surface = table[
        table["origin"].isin(_DOCS_SURFACE_ORIGINS) | (table["status"] != "untested")
    ].copy()
    feedstock = table[
        ~table["origin"].isin(_DOCS_SURFACE_ORIGINS) & (table["status"] == "untested")
    ]

    lines.append(
        f"**研究面 {len(surface)}** · 已过闸 {len(tested)} · PASS {(table['status'] == 'PASS').sum()}"
        f" · battery/公开 zoo 原料(站外) {len(feedstock)}"
        f"({'快照+ledger' if from_snapshot else '现算'})\n"
    )
    if skipped:
        miss = " · ".join(f"`{k}`" for k in sorted(skipped))
        lines.append(
            f"> 未加载的源:{miss}"
            f"(快照生成主机缺 `alphas` extra;跑一次 `uv run python research/export_catalog.py`"
            f" 装齐后重新生成即可补全)\n"
        )

    lines.append("## 原料库规模(不进正文表)\n\n| origin | 条数 | 角色 |\n|---|---|---|")
    role = {
        "generator": "组合模板 battery(低信息熵,窗口变体)",
        "qlib_alpha360": "公开特征集归档",
        "qlib_alpha158": "公开特征集归档",
        "tsfresh": "统计特征网格",
        "alpha191": "公开 zoo(见 public-alpha-libraries)",
        "alpha101": "公开 zoo(见 public-alpha-libraries)",
        "ta": "技术指标枚举",
        "scouted": "网络蒸馏种子(研究面)",
        "vault": "vault 产物(研究面)",
        "ledger": "手写研究族(研究面)",
    }
    for origin, n in table["origin"].value_counts().items():
        lines.append(f"| {origin} | {n} | {role.get(str(origin), '—')} |")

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

    scouted = surface[surface["origin"] == "scouted"].head(40)
    if not scouted.empty:
        lines.append("\n## Scouted 种子(摘录,最多 40)\n")
        lines.append("| id | 族 | tags | mechanism |")
        lines.append("|---|---|---|---|")
        for _, r in scouted.iterrows():
            lines.append(
                f"| {_cell(r['id'], 40)} | {_cell(r['family'], 24)} | "
                f"{_cell(r.get('tags', ''), 28)} | {_cell(r.get('mechanism', ''), 60)} |"
            )
    return "\n".join(lines)


# ------------------------------------------------------------------ mkdocs hooks


def on_config(config: Any) -> Any:
    backlog_nav = [
        {"票据看板快照(自动)": "live/backlog/tickets.md"},
        *({_BACKLOG_TITLES[name]: f"live/backlog/{name}.md"} for name in _BACKLOG_NAV_ORDER),
    ]
    section = {
        _SECTION: [
            *({k: v} for k, v in _FLAT_PAGES.items()),
            {"Backlog(跨轮记忆原文)": backlog_nav},
        ]
    }
    nav = config.get("nav")
    if isinstance(nav, list) and section not in nav:
        nav.append(section)
    return config


def on_files(files: Any, config: Any) -> Any:
    files.append(File.generated(config, _FLAT_PAGES["因子目录快照"], content=_gen_catalog()))
    files.append(File.generated(config, _FLAT_PAGES["Scout 洞见流"], content=_gen_insights()))
    files.append(File.generated(config, "live/backlog/tickets.md", content=_gen_tickets()))
    for name, body in _gen_backlog_pages().items():
        files.append(File.generated(config, f"live/backlog/{name}.md", content=body))
    return files
