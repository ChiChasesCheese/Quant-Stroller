"""Ledger → human Markdown projections (staged alpha report + docs scoreboard page).

Pure functions over a ledger DataFrame so pages regenerate deterministically from
committed ``research/ledger/*.parquet``, with no filesystem or network. Callers:

* ``research/alpha_report.py`` — staged funnel narrative (alpha factory / scan dumps)
* ``mkdocs_hooks/live_research.py`` — docs-site **research scoreboard** (``File.generated``)
* CLI ``quant scoreboard`` remains the terminal projection; this module does not replace it
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pandas as pd

from quant.backtest.trades import monte_carlo_trade_paths
from quant.experiment.ledger import STACKS, scoreboard

LEAD_SHARPE = 0.5  # deployment acceptance floor (net Sharpe), matches the BACKLOG bar

_STACK_HEADINGS: dict[str, str] = {
    "alpha": "alpha · 预测 edge(DSR vs 零假设)",
    "overlay": "overlay · 风险覆盖(读 ΔSharpe vs 裸基准;PASS ≠ alpha)",
    "book": "book · 组合拼装",
}

_SCOREBOARD_COLS = (
    "market",
    "family",
    "aliases",
    # qs-e1nu.23: whether the headline row declared itself a candidate at all. The CLI and the
    # web console both show it; without it the docs page is the one surface that can print an
    # UNDECLARED family without ever saying so. Live counts: of 143 families 20 declare
    # ``strategy``, 123 read ``undeclared`` — 4 of those are demoted, and the other 119 are
    # still candidates whose silence this column is the only place to see.
    "arm",
    "sharpe",
    "verdict",
    "blocked_by",
    "n_trials",
    "cum_trials",
    "dsr_prob",
    "n_runs",
)


def _fmt(v: object) -> str:
    return f"{float(v):+.2f}" if isinstance(v, int | float) and pd.notna(v) else "—"


def _md_cell(v: object, *, limit: int = 48) -> str:
    s = str(v if v is not None and not (isinstance(v, float) and pd.isna(v)) else "—")
    s = s.replace("|", "\\|").replace("\n", " ")
    return s[: limit - 1] + "…" if len(s) > limit else s


def scoreboard_markdown(
    ledger: pd.DataFrame,
    *,
    generated_at: str | None = None,
    title: str = "研究记分板(自动生成)",
    rel_up: str = "..",
    rel_sib: str = ".",
) -> str:
    """Honest stack-segmented scoreboard as a mkdocs page — **do not hand-edit the body**.

    Projects via :func:`quant.experiment.ledger.scoreboard` (same API as CLI / web).
    Chinese lead + footer live in this generator (warehouse_report pattern); table cells
    are overwritten on every docs build from ``research/ledger/*.parquet``.
    """
    lines: list[str] = [
        f"# {title}",
        "",
        "> 本页由 `mkdocs` 构建时从 `research/ledger/*.parquet` 经"
        " `quant.experiment.ledger.scoreboard` 投影生成 —— **不要手改表体**。"
        "数字 SoT 是 ledger 事件日志(ADR-0004);本页与 CLI `quant scoreboard` /"
        " web `/reports/scoreboard` 同口径。重构建即刷新。",
        "",
    ]
    if generated_at:
        lines.append(f"- 生成时间(UTC):`{generated_at}`")
        lines.append("")

    lines += [
        "## 怎么读本页",
        "",
        "按 **stack** 三段读:**alpha**(主张预测 edge)→ **overlay**(套在 book 上的风控/"
        "仓位覆盖,PASS 常只是 beta+抹平)→ **book**(组合拼装)。**禁止**把三层 PASS 合成"
        "「N 个 alpha 过闸」——那是 2026-07-07 混层事故。同层内按 `market` 分块;"
        "`cum_trials` = 该方向累计多重检验 N;`blocked_by` = REJECT 时最先失败的闸。"
        f"战役叙事仍在 [研究总账]({rel_up}/research-log.md);本页只摊开分母。",
        "",
    ]

    if ledger.empty:
        lines += [
            "_账本为空 —— 尚无 committed ledger 行。跑过 `run_experiment` 并提交"
            " `research/ledger/*.parquet` 后重构建即可。_",
            "",
        ]
        lines.append(_scoreboard_footer(rel_up=rel_up, rel_sib=rel_sib))
        return "\n".join(lines)

    board = scoreboard(ledger)
    n_runs = int(board["n_runs"].sum()) if "n_runs" in board.columns else len(ledger)
    n_fam = len(board)
    n_pass = int((board["verdict"] == "PASS").sum()) if "verdict" in board.columns else 0
    lines.append(
        f"**{n_runs}** runs · **{n_fam}** families(canonical) · "
        f"**{n_pass}** PASS({(n_pass / n_fam) if n_fam else 0:.0%} of families)"
    )
    lines.append("")
    if "stack" in board.columns and "verdict" in board.columns:
        lines.append("| stack | families | PASS |")
        lines.append("|---|---|---|")
        for stack in STACKS:
            sub = board[board["stack"] == stack]
            if sub.empty:
                continue
            lines.append(f"| `{stack}` | {len(sub)} | {int((sub['verdict'] == 'PASS').sum())} |")
        lines.append("")

    blocked = (
        board.loc[board["blocked_by"] != "-", "blocked_by"].value_counts()
        if "blocked_by" in board.columns
        else pd.Series(dtype=int)
    )
    if not blocked.empty:
        lines.append("REJECT 首败闸:" + " · ".join(f"`{g}` x{int(c)}" for g, c in blocked.items()))
        lines.append("")

    cols = [c for c in _SCOREBOARD_COLS if c in board.columns]
    for stack in STACKS:
        sub = board[board["stack"] == stack] if "stack" in board.columns else board.iloc[0:0]
        if sub.empty:
            continue
        lines.append(f"## {_STACK_HEADINGS.get(str(stack), str(stack))}")
        lines.append("")
        lines.append("| " + " | ".join(cols) + " |")
        lines.append("|" + "|".join(["---"] * len(cols)) + "|")
        for _, r in sub.iterrows():
            cells: list[str] = []
            for c in cols:
                if c == "sharpe":
                    cells.append(_fmt(r[c]))
                elif c == "dsr_prob":
                    cells.append(f"{float(r[c]):.2f}" if pd.notna(r.get(c)) else "—")
                else:
                    cells.append(_md_cell(r.get(c, "—")))
            lines.append("| " + " | ".join(cells) + " |")
        lines.append("")

    lines.append(_scoreboard_footer(rel_up=rel_up, rel_sib=rel_sib))
    return "\n".join(lines)


def _scoreboard_footer(*, rel_up: str, rel_sib: str) -> str:
    return "\n".join(
        [
            "## 相关页面",
            "",
            "| 方向 | 页面 |",
            "|---|---|",
            f"| 上游 | [实验框架]({rel_up}/reference/experiment-framework.md) · "
            f"[多重检验]({rel_up}/concepts/multiple-testing.md) · "
            f"[ADR-0004]({rel_up}/adr/0004-experiment-ledger-event-log-not-rdbms.md) |",
            f"| 下游 | [研究总账]({rel_up}/research-log.md) · "
            f"[策略思路库]({rel_up}/ideas/index.md) · "
            f"[给 AI Agent]({rel_up}/for-agents.md) |",
            f"| 同域 | [因子目录快照]({rel_sib}/factor-catalog.md) · "
            f"[Scout 洞见流]({rel_sib}/insights.md) · "
            f"[票据看板]({rel_sib}/backlog/tickets.md) |",
            "",
            "## 深入阅读 / 学习 / 拓展",
            "",
            f"- **站内:** [策略栈非 layer]({rel_up}/adr/0001-strategy-stack-not-layer.md) · "
            f"[能力速查]({rel_up}/reference/capabilities.md)",
            "- **源码:** `quant.experiment.ledger.scoreboard` · "
            "`quant.experiment.report.scoreboard_markdown` · CLI `quant scoreboard`",
            "- **维护:** agent **只写** `research/ledger/*.parquet`(经 `run_experiment`);"
            f"勿在 docs 手抄记分板表。叙事结论写 [研究总账]({rel_up}/research-log.md) / "
            f"[ideas]({rel_up}/ideas/index.md)。",
            "",
        ]
    )


def _markets(ledger: pd.DataFrame) -> pd.Series:
    """Market per row: the recorded ``market`` column, falling back to parsing the exp_id
    (``af_<mkt>_...`` / ``a26_..._<mkt>``) for rows written before market was persisted."""
    tokens = {"cn": "cn.stock", "us": "us.stock", "fx": "fx.spot", "crypto": "crypto.spot"}

    def parse(exp_id: str) -> str:
        parts = str(exp_id).split("_")
        for p in (*parts[:2], parts[-1]):  # factory: 2nd token; sweep: last token
            if p in tokens:
                return tokens[p]
        return ""

    ids = ledger.get("exp_id", pd.Series([""] * len(ledger)))
    parsed = ids.map(parse)
    col = ledger.get("market")
    if col is None:
        return parsed
    # nullable string: NaN/None -> <NA> (notna False), so mixed native+NaN ledgers
    # (union_by_name across old/new rows) fall back to exp_id parsing, never "nan".
    col = col.astype("string")
    use = col.notna() & (col.str.len() > 0)
    return col.where(use, parsed)


def staged_alpha_report(
    ledger: pd.DataFrame,
    *,
    candidates: list[dict[str, Any]] | None = None,
    title: str = "Alpha 扫描分阶段报告",
) -> str:
    """Render the ledger into a staged Markdown report (universe -> verdicts -> leads).

    All three stages read one projection — :func:`quant.experiment.ledger.scoreboard` — so the
    counts, the table and the lead list can never disagree with each other or with the CLI /
    web board. Counting raw PASS rows here instead was how a row the projection had already
    demoted to ``UNDECLARED`` still got announced as a **deployable lead** in the very same file
    (qs-e1nu.23). The unit of stages one and three is therefore a *family*, not a run.
    """
    lines = [f"# {title}", ""]
    if ledger.empty:
        lines += ["_账本为空 —— 扫描尚未产出任何判决。数据落齐后重跑生成。_"]
        return "\n".join(lines) + "\n"

    ledger = ledger.copy()
    ledger["market"] = _markets(ledger)  # native column or exp_id fallback, everywhere
    n = len(ledger)
    markets = sorted(m for m in ledger["market"].unique() if m)
    # Stages one and three read the **projection**, not the raw ledger (qs-e1nu.23). They used to
    # filter ``ledger[verdict == "PASS"]`` directly, so every row that :func:`scoreboard` judged
    # "undeclared" was revived here as a "deployable lead" -- measured on the live ledger, the
    # ``top_overlay_rig`` look-ahead oracle was headlined at net Sharpe +1.01, while stage two of
    # the very same markdown had already labelled the same family UNDECLARED (both sections go
    # through the same ``ScoreboardResponse`` / same Streamlit tab, so the contradiction would
    # appear on one screen). It also cures a family of duplicate placeholder rows: ``mvt_mom``
    # once took three lead slots with three rows at the same time.
    board = scoreboard(ledger)
    families = len(
        board
    )  # canonical basis, same source as the stage-two table body (aliases no longer count as two directions)
    passes = board[board["verdict"] == "PASS"] if "verdict" in board.columns else board.iloc[:0]
    leads = passes[
        pd.to_numeric(passes.get("sharpe", pd.Series(dtype=float)), errors="coerce") >= LEAD_SHARPE
    ]

    lines += [
        "## 阶段一 · 覆盖概览",
        "",
        f"- 已入账实验:**{n}** 条,覆盖 **{families}** 个因子族(canonical),市场 {markets or '—'}",
        f"- 通过双闸门(PASS):**{len(passes)}** 族;其中净 Sharpe ≥ {LEAD_SHARPE} 的**可部署 lead**:**{len(leads)}** 族",
        "",
        "## 阶段二 · 各族最优判决(记分板)",
        "",
        "> 每族取 max-Sharpe 的**候选**那次,附判决与被拦闸门。自上而下读即多重检验现实:"
        "试了多少族、多少过闸。",
        "",
    ]
    cols = [
        c
        for c in (
            "family",
            "market",
            "arm",
            "sharpe",
            "verdict",
            "blocked_by",
            "cum_trials",
            "dsr_prob",
        )
        if c in board.columns
    ]
    top = board.sort_values("sharpe", ascending=False).head(30)  # top 30 families by Sharpe
    lines += [
        "> `cum_trials` = 该方向累计多重检验计数(诚实的 N);`dsr_prob` = Deflated Sharpe 通过概率。",
        "",
        "| " + " | ".join(cols) + " |",
        "|" + "|".join(["---"] * len(cols)) + "|",
    ]
    for _, r in top.iterrows():
        cells = []
        for c in cols:
            if c == "sharpe":
                cells.append(_fmt(r[c]))
            elif c == "dsr_prob":
                cells.append(f"{float(r[c]):.2f}" if pd.notna(r.get(c)) else "—")
            else:
                cells.append(str(r.get(c, "—")))
        lines.append("| " + " | ".join(cells) + " |")
    lines.append(f"\n_(共 {families} 个因子族,上表为 Sharpe 前 30)_")

    lines += ["## 阶段三 · 可部署 lead", ""]
    if leads.empty:
        lines += [
            "**本轮无 lead。** 所有过闸信号净 Sharpe 均 < "
            f"{LEAD_SHARPE},或被 Deflated Sharpe/成本/结构闸拦下 —— 框架在说真话,不是失败。",
            "",
        ]
    else:
        src = {c["id"]: c for c in (candidates or [])}
        for _, r in leads.sort_values("sharpe", ascending=False).iterrows():
            fam = str(r.get("family", "")).replace("a26_", "")
            meta = src.get(fam, {})
            tag = (
                f" —— {meta.get('name', '')} · {meta.get('source', '')}".rstrip(" ·—")
                if meta
                else ""
            )
            lines.append(
                f"- **{r.get('family')}** @ {r.get('market', '—')}: 净 Sharpe {_fmt(r.get('sharpe'))}{tag}"
            )
            if meta.get("mechanism"):
                lines.append(f"  - 机制:{meta['mechanism']}")
        lines.append("")

    lines += [
        "---",
        "_本报告由 `quant.experiment.report.staged_alpha_report` 从账本确定性生成;重跑即刷新。_",
    ]
    return "\n".join(lines) + "\n"


def monte_carlo_section(
    trades: pd.DataFrame | pd.Series | Sequence[float],
    *,
    n_paths: int = 2000,
    block: int = 1,
    seed: int = 0,
    ruin_equity: float = 0.0,
    title: str = "交易序列 Monte Carlo(报告层,非闸门)",
) -> str:
    """Render a block-bootstrap drawdown/ruin section for one strategy's trade sequence.

    ``trades`` is a trade table (uses its ``pnl`` column), a P&L Series, or a raw sequence
    of per-trade contributions. Pure and deterministic in ``seed``: the realized backtest
    is one ordering; this shows the drawdown quantiles and ruin probability across
    reshuffled orderings, so a lucky/unlucky sequence is visible rather than trusted.
    """
    if isinstance(trades, pd.DataFrame):
        pnls: Sequence[float] | pd.Series = (
            trades["pnl"] if "pnl" in trades.columns else pd.Series(dtype=float)
        )
    else:
        pnls = trades

    mc = monte_carlo_trade_paths(
        pnls, n_paths=n_paths, block=block, seed=seed, ruin_equity=ruin_equity
    )
    lines = [f"## {title}", ""]
    if mc.n_trades == 0:
        lines += ["_无交易 —— 无可自助抽样的序列。_", ""]
        return "\n".join(lines) + "\n"

    lines += [
        f"> 对 **{mc.n_trades}** 笔交易做 **{mc.n_paths}** 次 circular block-bootstrap"
        f"(block={mc.block},seed={seed}),权益起点 1.0、逐笔加性累加。破产线 = "
        f"权益触及 {mc.ruin_equity:.2f}。**报告层,不参与判决。**",
        "",
        f"- 实测顺序最大回撤:**{mc.observed_max_drawdown:.1%}**;自助中位终值权益:"
        f"**{mc.median_terminal_equity:.2f}**",
        f"- **破产概率(权益曾 ≤ {mc.ruin_equity:.2f}):{mc.ruin_prob:.1%}**",
        "",
        "| 分位 | 最大回撤(≤ 该值的路径占比) |",
        "|---|---|",
    ]
    for q in sorted(mc.drawdown_quantiles):
        lines.append(f"| p{int(q * 100)} | {mc.drawdown_quantiles[q]:.1%} |")
    lines += [
        "",
        f"_读法:p95 回撤 {mc.drawdown_quantiles.get(0.95, 0.0):.1%} = 95% 的重排序路径最大"
        "回撤不超过此值;实测回撤若远低于高分位,说明实测顺序偏幸运。_",
        "",
    ]
    return "\n".join(lines) + "\n"
