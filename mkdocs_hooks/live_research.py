"""mkdocs hook -- live research pages (factor-catalog snapshot / Scout insight stream / beads
ticket board / research scoreboard), generated automatically at build time.

Same ``File.generated`` virtual-page pattern as ``research_reports.py``: no on-disk copies, a
single source of truth. CI's docs job and the Cloudflare deploy both run the same
``mkdocs build``, so any push to main (including the daily insight archive pushed directly by the
cloud routine) refreshes these pages on the docs site automatically.

The factor-catalog snapshot is generated honestly from whatever sources are loadable in the build
environment (when the ``alphas`` extra is missing, ta_cn/ta/tsfresh go into a skipped notice, the
same contract as the web endpoint); the full interactive table is in the web console at
``/reports/factor-zoo``.

The research scoreboard is projected from the committed ``research/ledger/*.parquet`` via
``scoreboard()`` -- the same definition as the CLI ``quant scoreboard`` / web
``/reports/scoreboard``; do not edit the table body by hand.

2026-07-18: the ``research/backlog/*.md`` narrative pages are retired (gitignored); open work is
rendered only as the ``tickets.jsonl`` board. Use ``bd ready`` to pick up work.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from mkdocs.structure.files import File

_ROOT = Path(__file__).resolve().parent.parent
_SECTION = "研究实况(构建时自动生成)"
_FLAT_PAGES = {
    "研究记分板(ledger)": "live/scoreboard.md",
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


# ------------------------------------------------------------------ tickets (beads mirror)

_TICKETS_STATUS_ORDER = ("in_progress", "blocked", "open", "closed")
_TICKETS_PRIO = {0: "P0", 1: "P1", 2: "P2", 3: "P3", 4: "P4"}


def _tickets_git_date(path: Path) -> str:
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


def _live_bd_rows() -> list[dict[str, Any]] | None:
    """Read the live beads DB at build time. ``None`` when ``bd`` is not on this host.

    The board must show bd as it is **at build time**, not whenever someone last remembered to
    re-export. Where ``bd`` exists (any dev box, any deploy triggered from the repo) that is
    exactly what happens; the committed mirror is only the fallback for hosts without it
    (cloud docs builders), which is why the trigger script re-exports before pushing.
    """
    if shutil.which("bd") is None:
        return None
    try:
        out = subprocess.run(
            ["bd", "export"], capture_output=True, text=True, cwd=_ROOT, timeout=60, check=True
        ).stdout
    except Exception:  # bd present but unusable (no DB, dolt offline) — fall back, never fail
        return None
    rows = [json.loads(ln) for ln in out.splitlines() if ln.strip()]
    return rows or None


def _live_footer(*, depth: str = "live") -> str:
    """Footer links relative to generated page location.

    ``live`` → ``live/*.md``; ``backlog`` → ``live/backlog/*.md``.
    """
    if depth == "backlog":
        up, sib = "../..", ".."
    else:
        up, sib = "..", "."
    return (
        "\n## 相关页面\n\n"
        "| 方向 | 页面 |\n"
        "|---|---|\n"
        f"| 上游 | [给 AI Agent]({up}/for-agents.md) · [在飞工作]({up}/work-in-flight.md) |\n"
        f"| 下游 | [接票工作流]({up}/guides/agent-ticket-workflow.md) · "
        f"[研究总账]({up}/research-log.md) |\n"
        f"| 同域 | [因子目录快照]({sib}/factor-catalog.md) · "
        f"[Scout 洞见流]({sib}/insights.md) |\n"
        "\n"
        "## 深入阅读 / 学习 / 拓展\n\n"
        f"- **站内:** [ADR-0005 scout]({up}/adr/0005-scout-idea-funnel-event-log-agent-triage.md) · "
        f"[公开 alpha 库]({up}/reference/public-alpha-libraries.md)\n"
        "- **工具:** `bd ready` · `scripts/refresh_ticket_mirror.sh` · 本地 `npx beads-ui start`\n"
    )


def _gen_tickets() -> str:
    path = _ROOT / "research" / "backlog" / "tickets.jsonl"
    live = _live_bd_rows()
    lines = [
        "# 票据看板(自动)\n",
        "> **自动纳入页。** 实时事实源是 `bd`;无 bd 主机回落 `research/backlog/tickets.jsonl`。"
        "本地看板:`npx beads-ui start`。表体勿手改。\n",
    ]
    if live is not None:
        lines.append(
            "> **本页为构建时从 `bd` 直接读取的实时状态**"
            f"(构建于 {datetime.now(tz=UTC):%Y-%m-%d %H:%M} UTC)。\n"
        )
        rows = live
    elif path.exists():
        lines.append(
            "> **回落镜像:** 本次构建主机没有 `bd`,读 committed "
            "`research/backlog/tickets.jsonl`——**新鲜度以镜像提交日为准**。\n"
        )
        rows = [
            json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()
        ]
    else:
        lines.append("(无 `bd`、亦无镜像 —— 跑 `scripts/refresh_ticket_mirror.sh`。)")
        lines.append(_live_footer(depth="backlog"))
        return "\n".join(lines)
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
    stamp = (
        "数据源:**bd 实时**"
        if live is not None
        else f"数据源:镜像(提交日 **{_tickets_git_date(path)}**)"
    )
    lines.append(
        f"{stamp} · 开放 **{len(open_rows)}**"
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
    lines.append(_live_footer(depth="backlog"))
    return "\n".join(lines)


# ------------------------------------------------------------------ insights


def _gen_insights() -> str:
    root = _ROOT / "research" / "insights"
    lines = [
        "# Scout 洞见流\n",
        "> **自动纳入页**(勿手改表体):构建时取自 `research/insights/`"
        "(cloud routine 每日直推 + agent curated)。分档 = 搜索预算定价;"
        "方法见 [Scout 洞见管线](../concepts/video-scout-pipeline.md);"
        "交互版 web `/reports/insights`。\n",
    ]
    try:
        from quant.scout.insights import load_insights

        df = load_insights(root=root)
    except Exception:
        df = None
    if df is None or df.empty:
        lines.append("(尚无归档 —— 跑 `uv run quant insights` 生成当日洞见。)")
        lines.append(_live_footer(depth="live"))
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
    lines.append(_live_footer(depth="live"))
    return "\n".join(lines)


# ------------------------------------------------------------------ factor catalog


# The docs site shows only high-information entities: ledger verdicts + scouted/vault.
# generator/qlib/tsfresh/ta/alpha101/191 are battery raw material or public zoo archives; the
# full table is at web `/reports/factor-zoo`, not two thousand untested rows on the textbook site.
_DOCS_SURFACE_ORIGINS = frozenset({"scouted", "vault", "ledger"})


def _gen_catalog() -> str:
    lines = [
        "# 因子目录快照(研究面)\n",
        "> **自动纳入页**(勿手改表体):实体优先读 `research/catalog/`;判决每次构建对",
        "> committed ledger **现读现 join**。本页**只列研究面**(scouted / vault / ledger",
        "> 已过闸)——generator 窗口网格、qlib/tsfresh/ta/Alpha101·191 等是 battery 原料或",
        "> 公开 zoo,不是可部署 alpha 清单。全量交互表在 web `/reports/factor-zoo`;",
        "> 方法见[统一因子目录](../deep/factor-catalog.md)·归档见",
        "> [公开 alpha 因子库](../reference/public-alpha-libraries.md)(OSAP **未**一等公民接入)。\n",
    ]
    try:
        import pandas as pd

        from quant.alpha.catalog import join_ledger_status, load_or_build_entries_table
        from quant.experiment.ledger import candidate_rows, load_ledger

        research = _ROOT / "research"
        try:
            # Display seam (qs-e1nu.23) — see quant.experiment.ledger.load_ledger.
            ledger = load_ledger(research / "ledger", tolerate_unreadable=True)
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
        # Same candidate rule as the research scoreboard page (qs-e1nu.23) — two pages of one site must
        # not disagree about whether a row is this direction's result.
        table = join_ledger_status(entities, ledger, candidates=candidate_rows(ledger))
    except (
        Exception
    ) as e:  # degrade the page when the build env lacks deps; don't break the whole site
        lines.append(f"(本次构建环境无法生成快照:`{type(e).__name__}: {e}`)")
        lines.append(_live_footer(depth="live"))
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
    lines.append(_live_footer(depth="live"))
    return "\n".join(lines)


# ------------------------------------------------------------------ scoreboard (ledger)


def _gen_scoreboard() -> str:
    """Build-time projection of ``research/ledger`` — agents must not hand-edit the body."""
    stamp = f"{datetime.now(tz=UTC):%Y-%m-%d %H:%M}"
    try:
        from quant.experiment.ledger import load_ledger
        from quant.experiment.report import scoreboard_markdown

        # Display seam (qs-e1nu.23) — see quant.experiment.ledger.load_ledger.
        ledger = load_ledger(_ROOT / "research" / "ledger", tolerate_unreadable=True)
        return scoreboard_markdown(ledger, generated_at=stamp)
    except (
        Exception
    ) as e:  # degrade the page when the build env lacks deps; don't break the whole site
        return (
            "# 研究记分板(自动生成)\n\n"
            "> 本页由构建时从 `research/ledger/*.parquet` 投影 —— **不要手改表体**。\n\n"
            f"(本次构建环境无法生成:`{type(e).__name__}: {e}`)\n"
        )


# ------------------------------------------------------------------ mkdocs hooks


def on_config(config: Any) -> Any:
    section = {
        _SECTION: [
            *({k: v} for k, v in _FLAT_PAGES.items()),
            {"票据看板(bd 实时)": "live/backlog/tickets.md"},
        ]
    }
    nav = config.get("nav")
    if isinstance(nav, list) and section not in nav:
        nav.append(section)
    return config


def on_files(files: Any, config: Any) -> Any:
    files.append(
        File.generated(config, _FLAT_PAGES["研究记分板(ledger)"], content=_gen_scoreboard())
    )
    files.append(File.generated(config, _FLAT_PAGES["因子目录快照"], content=_gen_catalog()))
    files.append(File.generated(config, _FLAT_PAGES["Scout 洞见流"], content=_gen_insights()))
    files.append(File.generated(config, "live/backlog/tickets.md", content=_gen_tickets()))
    return files
