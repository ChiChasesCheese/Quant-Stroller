"""Append-only experiment ledger: one parquet file per run, DuckDB read-only query."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
import pandas as pd


def record(row: dict[str, Any], *, root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    exp_id = str(row["exp_id"])
    path = root / f"{exp_id}.parquet"
    pd.DataFrame([row]).to_parquet(path, index=False)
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
    cols = ["family", "sharpe", "verdict", "blocked_by", "n_trials", "n_runs"]
    return best[cols].sort_values("sharpe", ascending=False).reset_index(drop=True)
