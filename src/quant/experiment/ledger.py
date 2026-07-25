"""Append-only experiment ledger: one parquet file per run, DuckDB read-only query."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from quant.experiment.family_aliases import canonical_family, names_for_family


def record(row: dict[str, Any], *, root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    exp_id = str(row["exp_id"])
    path = root / f"{exp_id}.parquet"
    # Atomic write: to a unique temp file then os.replace. A concurrent reader
    # (family_history's load_ledger globs the whole dir) must never see a half-written
    # parquet — os.replace is atomic on POSIX, so any file that EXISTS is complete.
    # This makes the ledger safe under parallel run_queue workers (each writes its own
    # exp_id, and the rename means no partial-file reads).
    tmp = root / f".{exp_id}.{os.getpid()}.tmp"
    pd.DataFrame([row]).to_parquet(tmp, index=False)
    os.replace(tmp, path)
    return path


def load_ledger(root: Path) -> pd.DataFrame:
    files = sorted(Path(root).glob("*.parquet"))
    if not files:
        return pd.DataFrame()
    glob = str(Path(root) / "*.parquet")
    # union_by_name tolerates schema evolution across runs: gate columns vary (e.g. the
    # optional trade_mode gate only exists when an experiment named a market), and a row
    # missing a column reads as NULL instead of failing the whole load.
    return duckdb.sql(f"SELECT * FROM read_parquet('{glob}', union_by_name=true)").df()


def family_history(
    root: Path, family: str, *, exclude_exp_id: str | None = None
) -> tuple[int, float | None]:
    """Cumulative multiple-testing history for one research direction (BACKLOG: 累计 DSR).

    Returns ``(prior_trials, realized_sr_std)`` over every ledger run of ``family``:

    * ``prior_trials`` — the total N a Deflated Sharpe should be charged when the direction
      is revisited across rounds (forgetting prior sweeps makes the gate systematically too
      lenient — Bailey & López de Prado). Charge semantics live in
      :func:`_cumulative_trials`: alias lineages that accumulated independently are summed;
      rows whose ``n_trials_effective`` embedded the full alias-union at write time
      (``n_trials_effective_scope == "family-union"``) are taken by max.
    * ``realized_sr_std`` — the std of the family's recorded Sharpes, the DSR paper's
      trial-dispersion estimate; ``None`` until ≥3 runs exist (not estimable earlier).

    ``exclude_exp_id`` drops the current experiment's own (about-to-be-overwritten) row, so
    re-running one exp_id never charges itself as history.
    """
    ledger = load_ledger(root)
    if ledger.empty or "family" not in ledger.columns:
        return 0, None
    # Alias spellings count as the same direction (qs-dgj) — no parquet rewrite.
    rows = ledger[ledger["family"].isin(names_for_family(family))]
    if exclude_exp_id is not None and "exp_id" in rows.columns:
        rows = rows[rows["exp_id"] != exclude_exp_id]
    if rows.empty:
        return 0, None
    prior = _cumulative_trials(rows)
    empty = pd.Series(dtype=float)
    sharpes = pd.to_numeric(rows.get("sharpe", empty), errors="coerce").dropna()
    sr_std = float(sharpes.std()) if len(sharpes) >= 3 else None
    return prior, sr_std


def _cumulative_trials(rows: pd.DataFrame) -> int:
    """Cumulative multiple-testing charge over rows that form ONE research direction.

    Row classes by ``n_trials_effective_scope``:

    * ``"family-union"`` — ``n_trials_effective`` embedded the FULL alias-union history at
      write time, so the max of these rows alone is the direction's honest running total
      (idempotent under re-runs and shared sweep budgets).
    * anything else (legacy / pre-union / ``"local"`` opt-out) — written while each
      spelling (lineage) accumulated its charge independently, so lineages must be
      SUMMED: within one spelling, max ``n_trials_effective`` if present (that lineage's
      full charge at write time), else the sum of local ``n_trials``. Taking the max
      ACROSS spellings would silently forgive the smaller lineage's charge — the exact
      leniency hole a registered alias (qs-dgj) must not open.

    Result: ``max(union charge, sum of per-lineage charges)`` — never lenient. Residual
    bias is conservative only (an alias registered after union rows exist keeps its
    pre-merge charge visible until a newer union row embeds it).
    """
    if rows.empty:
        return 0
    empty = pd.Series(dtype=float)
    eff = pd.to_numeric(rows.get("n_trials_effective", empty), errors="coerce").reindex(rows.index)
    scope_col = rows.get("n_trials_effective_scope")
    if scope_col is None:
        scope = pd.Series("", index=rows.index)
    else:
        scope = scope_col.map(lambda v: "" if pd.isna(v) else str(v))
    union_eff = eff[scope == "family-union"].dropna()
    union_charge = int(union_eff.max()) if len(union_eff) else 0
    pre = rows[scope != "family-union"]
    lineage_total = 0
    if not pre.empty:
        fam = pre["family"].map(str) if "family" in pre.columns else pd.Series("", index=pre.index)
        for _, sub in pre.groupby(fam):
            sub_eff = pd.to_numeric(sub.get("n_trials_effective", empty), errors="coerce").dropna()
            if len(sub_eff):
                lineage_total += int(sub_eff.max())
            else:
                lineage_total += int(
                    pd.to_numeric(sub.get("n_trials", empty), errors="coerce").fillna(0).sum()
                )
    return max(union_charge, lineage_total)


# 策略栈层(strategy stack)。命名用 ``stack`` 而非 ``layer``——"layer" 在本仓是数据分层
# (L0/L1/L2)的 canonical 词,一词两义正是 2026-07-07 scoreboard 混层事故的根(macro
# vol-target overlay 的 PASS 和横截面 alpha 同榜,读成"6 个 alpha 通过")。见 ADR-0001。
#   alpha   — 选股/择时信号:主张预测性 edge,该问 "DSR vs 零假设"
#   overlay — 风险/仓位覆盖(vol-target / VRP 降险 / 止损),套在已有 book 上:
#             该问 "vs 裸 benchmark 的净增益"(DSR PASS 常只是 beta+风控抹平曲线)
#   book    — 组合层拼装(risk-parity / ERC / 多 sleeve):该问 组合质量 + 尾部
STACKS: tuple[str, ...] = ("alpha", "overlay", "book")

# family 名前缀 -> stack 的回填映射(legacy 行没有 stack 列;新实验可显式传 stack=)。
_STACK_PREFIXES: tuple[tuple[str, str], ...] = (
    ("macro_overlay", "overlay"),
    ("macro_vol_target", "overlay"),
    ("mvt_", "overlay"),  # mvt = macro_vol_target 的缩写别名(同一策略,历史命名)
    ("vrp_", "overlay"),
    ("risk_parity", "book"),
    ("erc", "book"),
    ("multi_asset", "book"),
    ("ensemble", "book"),
)


def infer_stack(family: str) -> str:
    """Classify a family name into its strategy-stack level (legacy-row backfill).

    Explicit ``stack=`` at record time always wins; this prefix map only covers the
    known historical families. Anything unrecognized is ``alpha`` — the default claim
    an experiment makes (including single-asset timing, which asserts an edge)."""
    for prefix, stack in _STACK_PREFIXES:
        if family.startswith(prefix):
            return stack
    return "alpha"


# 市场维度(market)是 ledger 的一等键:一个判决只对「它跑过的市场」成立——US 上
# REJECT 的动量搬到 CN 不自动复活,CN 微盘 PASS 也不外推到 US。新实验必须传
# run_experiment(market=...)(同时管年化日历/trade_mode 闸/成本档);历史行按
# family 名前缀回填,但**只回填无歧义的**(fx_/crypto_ 写在名字里),其余留空——
# 错标市场比空白更毒(空白会被追查,错标会被当真)。一个 family 先测哪个市场的
# 「依据」= 数据可得性 x propshop 容量庇护:US(committed 日线基线 + PIT 成分)是
# 横截面默认试验场;CN(fornax jqdata,T+1/涨跌停/no-short 由 MarketStructure 施加)
# 是微盘容量角落的主场;crypto(okx 24/7)/FX 只在信号天然属于该市场时用。
_MARKET_PREFIXES: tuple[tuple[str, str], ...] = (
    ("fx_", "fx.spot"),
    ("dc_fx", "fx.spot"),
    ("crypto_", "crypto.spot"),
    ("dc_crypto", "crypto.spot"),
)


def infer_market(family: str) -> str:
    """Backfill a legacy row's market from its family name — unambiguous prefixes only.

    Anything not literally named after its market returns "" (unknown): a wrong
    market label poisons the per-market scoreboard, an empty one just asks a question.
    """
    for prefix, market in _MARKET_PREFIXES:
        if family.startswith(prefix):
            return market
    return ""


_GATE_COLS = [
    "gate_data_quality",
    "gate_truncation_invariance",
    "gate_trade_mode",
    "gate_deflated_sharpe",
    "gate_crowding",
]


def _blocked_by(row: pd.Series) -> str:
    """The first gate that failed for a rejected run, or '-' for a pass."""
    if str(row.get("verdict")) == "PASS":
        return "-"
    for g in _GATE_COLS:
        if str(row.get(g)) == "fail":
            return g.replace("gate_", "")
    return "-"


def scoreboard(ledger: pd.DataFrame) -> pd.DataFrame:
    """Honest research scoreboard: the best (max-Sharpe) run per family, sorted descending,
    annotated with the verdict, the gate that blocked it, and how many runs that family took.

    Reading it top-to-bottom is the multiple-testing reality made visible — how many distinct
    families were tried and how few cleared the gates (the N behind the Deflated Sharpe).

    Family aliases (``config/family_aliases.json``) collapse to the canonical name so
    ``mvt_mom`` and ``macro_vol_target_momentum`` do not double-count as two directions.
    Non-canonical spellings that appeared are retained in the ``aliases`` column.
    """
    if ledger.empty:
        return ledger
    df = ledger.copy()
    df["blocked_by"] = df.apply(_blocked_by, axis=1)
    df["_canonical"] = df["family"].map(lambda f: canonical_family(str(f)))
    best = df.loc[df.groupby("_canonical")["sharpe"].idxmax()].copy()
    best["family"] = best["_canonical"]
    best["n_runs"] = df.groupby("_canonical").size().reindex(best["_canonical"]).to_numpy()
    # Visible alias debt: other spellings present in the ledger for this direction.
    alias_labels: dict[str, str] = {}
    for canon, spellings in df.groupby("_canonical")["family"]:
        others = sorted({str(x) for x in spellings if str(x) != str(canon)})
        alias_labels[str(canon)] = ",".join(others) if others else "-"
    best["aliases"] = best["_canonical"].map(alias_labels).to_numpy()
    # cumulative multiple-testing charge per direction — the honest N behind the family's
    # Deflated Sharpe across rounds. Same semantics as family_history (_cumulative_trials):
    # union-scoped rows win by max; pre-union alias lineages are summed, never max'd.
    cum = {str(canon): _cumulative_trials(sub) for canon, sub in df.groupby("_canonical")}
    best["cum_trials"] = best["_canonical"].map(cum).astype(int).to_numpy()
    if "dsr_prob" not in df.columns:
        best["dsr_prob"] = float("nan")
    # 策略栈层:新行带 stack 列,legacy 行按 family 名回填 —— 三层永不再同榜排序,
    # overlay 的 beta+风控 Sharpe 不能压在 alpha 头上冒充最强结果。
    if "stack" not in best.columns:
        best["stack"] = pd.NA
    best["stack"] = best["stack"].fillna(best["family"].map(infer_stack))
    # 市场维度:显式记录的 market 永远优先;legacy 空行按无歧义前缀回填,其余留空。
    # 排序按 (stack, market, sharpe) —— 同一层内按市场分块,表读起来就是
    # 「每个市场一段」;一个 family 换市场重测就是新的一行,判决不跨市场外推。
    if "market" not in best.columns:
        best["market"] = ""
    best["market"] = best["market"].fillna("")
    inferred = best["family"].map(infer_market)
    best.loc[best["market"] == "", "market"] = inferred[best["market"] == ""]
    # deployable = confirmed AND incubation.passed (CONTEXT.md / qs-av1). Absent
    # on legacy rows → NA so the desk column always exists without inventing True.
    if "deployable" not in best.columns:
        best["deployable"] = pd.NA
    cols = [
        "stack",
        "market",
        "family",
        "aliases",
        "sharpe",
        "verdict",
        "blocked_by",
        "n_trials",
        "cum_trials",
        "dsr_prob",
        "n_runs",
        "deployable",
    ]
    best["_stack_order"] = best["stack"].map(list(STACKS).index)
    out = best.sort_values(["_stack_order", "market", "sharpe"], ascending=[True, True, False])
    return out[cols].reset_index(drop=True)
