"""Append-only experiment ledger: one parquet file per run, DuckDB read-only query."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd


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
      lenient — Bailey & López de Prado). Computed as the max of the rows' recorded
      ``n_trials_effective`` (each row's full charge at write time — idempotent under
      re-runs and shared sweep budgets); legacy rows fall back to summing local ``n_trials``.
    * ``realized_sr_std`` — the std of the family's recorded Sharpes, the DSR paper's
      trial-dispersion estimate; ``None`` until ≥3 runs exist (not estimable earlier).

    ``exclude_exp_id`` drops the current experiment's own (about-to-be-overwritten) row, so
    re-running one exp_id never charges itself as history.
    """
    ledger = load_ledger(root)
    if ledger.empty or "family" not in ledger.columns:
        return 0, None
    rows = ledger[ledger["family"] == family]
    if exclude_exp_id is not None and "exp_id" in rows.columns:
        rows = rows[rows["exp_id"] != exclude_exp_id]
    if rows.empty:
        return 0, None
    # Each new-format row records ``n_trials_effective`` = the family's FULL charge at write
    # time (its own budget + all history), so the running total is the MAX of that column —
    # idempotent under re-runs and under sweeps whose points share one pre-registered grid
    # budget (summing would double-charge both). Legacy rows (no such column) fall back to
    # summing their local ``n_trials``.
    empty = pd.Series(dtype=float)
    eff = pd.to_numeric(rows.get("n_trials_effective", empty), errors="coerce").dropna()
    if len(eff):
        prior = int(eff.max())
    else:
        prior = int(pd.to_numeric(rows.get("n_trials", empty), errors="coerce").fillna(0).sum())
    sharpes = pd.to_numeric(rows.get("sharpe", empty), errors="coerce").dropna()
    sr_std = float(sharpes.std()) if len(sharpes) >= 3 else None
    return prior, sr_std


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
    families were tried and how few cleared the gates (the N behind the Deflated Sharpe)."""
    if ledger.empty:
        return ledger
    df = ledger.copy()
    df["blocked_by"] = df.apply(_blocked_by, axis=1)
    best = df.loc[df.groupby("family")["sharpe"].idxmax()].copy()
    best["n_runs"] = df.groupby("family").size().reindex(best["family"]).to_numpy()
    # cumulative multiple-testing charge per direction — the honest N behind the family's
    # Deflated Sharpe across rounds. Same semantics as family_history: max of each row's
    # full-charge-at-write-time (n_trials_effective), falling back to summing local
    # n_trials for legacy rows that predate the column.
    if "n_trials_effective" in df.columns:
        eff = pd.to_numeric(df["n_trials_effective"], errors="coerce")
    else:
        eff = pd.Series(float("nan"), index=df.index)
    local_sum = (
        pd.to_numeric(df.get("n_trials"), errors="coerce").fillna(0).groupby(df["family"]).sum()
    )
    eff_max = eff.groupby(df["family"]).max()
    cum = eff_max.fillna(local_sum)
    best["cum_trials"] = cum.reindex(best["family"]).astype(int).to_numpy()
    if "dsr_prob" not in df.columns:
        best["dsr_prob"] = float("nan")
    cols = [
        "family",
        "sharpe",
        "verdict",
        "blocked_by",
        "n_trials",
        "cum_trials",
        "dsr_prob",
        "n_runs",
    ]
    if "market" in best.columns:  # carry market through when the ledger recorded it
        cols.insert(1, "market")
    return best[cols].sort_values("sharpe", ascending=False).reset_index(drop=True)
