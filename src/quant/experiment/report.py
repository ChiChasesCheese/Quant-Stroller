"""Staged alpha report: the append-only ledger rendered as a phased Markdown narrative.

The human-facing end of the automated funnel (pull -> clean -> stage L2 -> mine -> gate
-> ledger -> HERE). Pure function over a ledger DataFrame so it regenerates
deterministically from committed artifacts, with no filesystem or network. The research
CLI (``research/alpha_report.py``) is the thin wrapper that loads the ledger and writes
the file; the dashboard can call the same function.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from quant.experiment.ledger import scoreboard

LEAD_SHARPE = 0.5  # deployment acceptance floor (net Sharpe), matches the BACKLOG bar


def _fmt(v: object) -> str:
    return f"{float(v):+.2f}" if isinstance(v, int | float) and pd.notna(v) else "—"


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
    """Render the ledger into a staged Markdown report (universe -> verdicts -> leads)."""
    lines = [f"# {title}", ""]
    if ledger.empty:
        lines += ["_账本为空 —— 扫描尚未产出任何判决。数据落齐后重跑生成。_"]
        return "\n".join(lines) + "\n"

    ledger = ledger.copy()
    ledger["market"] = _markets(ledger)  # native column or exp_id fallback, everywhere
    n = len(ledger)
    markets = sorted(m for m in ledger["market"].unique() if m)
    families = ledger["family"].nunique() if "family" in ledger.columns else 0
    passes = (
        ledger[ledger.get("verdict") == "PASS"] if "verdict" in ledger.columns else ledger.iloc[:0]
    )
    leads = passes[
        pd.to_numeric(passes.get("sharpe", pd.Series(dtype=float)), errors="coerce") >= LEAD_SHARPE
    ]

    lines += [
        "## 阶段一 · 覆盖概览",
        "",
        f"- 已入账实验:**{n}** 条,覆盖 **{families}** 个因子族,市场 {markets or '—'}",
        f"- 通过双闸门(PASS):**{len(passes)}** 条;其中净 Sharpe ≥ {LEAD_SHARPE} 的**可部署 lead**:**{len(leads)}** 条",
        "",
        "## 阶段二 · 各族最优判决(记分板)",
        "",
        "> 每族取 max-Sharpe 那次,附判决与被拦闸门。自上而下读即多重检验现实:试了多少族、多少过闸。",
        "",
    ]
    board = scoreboard(ledger)
    cols = [
        c
        for c in ("family", "market", "sharpe", "verdict", "blocked_by", "cum_trials", "dsr_prob")
        if c in board.columns
    ]
    board = board.sort_values("sharpe", ascending=False).head(30)  # top 30 families by Sharpe
    lines += [
        "> `cum_trials` = 该方向累计多重检验计数(诚实的 N);`dsr_prob` = Deflated Sharpe 通过概率。",
        "",
        "| " + " | ".join(cols) + " |",
        "|" + "|".join(["---"] * len(cols)) + "|",
    ]
    for _, r in board.iterrows():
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
