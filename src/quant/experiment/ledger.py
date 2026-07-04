"""Append-only experiment ledger: one parquet file per run, DuckDB read-only query."""

from __future__ import annotations

from dataclasses import dataclass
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


def _cumulative_count(fam: pd.DataFrame) -> int:
    """Honest cumulative trial count under BOTH recording patterns: a sweep that
    records every row (rows = trials) and one that records only the best row
    carrying the full grid size (max n_trials = trials). Taking the max is never
    less honest than either reading."""
    n_col = pd.to_numeric(fam.get("n_trials"), errors="coerce").max()
    return max(len(fam), 0 if pd.isna(n_col) else int(n_col))


@dataclass(frozen=True)
class FamilyTrials:
    """The multiple-testing memory of one family, read from the append-only ledger.

    ``rows`` = recorded runs; ``max_declared`` = the largest n_trials any of them
    declared (a sweep's grid size); ``sr_std`` = realized spread of the family's
    recorded Sharpes once >= 5 rows exist (Bailey & López de Prado's
    estimate-the-trials-distribution-from-the-trials-you-ran), else None.
    """

    rows: int
    max_declared: int
    sr_std: float | None

    @property
    def count(self) -> int:
        """Cumulative honest N (what the scoreboard shows as cum_trials)."""
        return max(self.rows, self.max_declared)

    def charge(self, declared: int) -> int:
        """The N a NEW run must pay: at least its own declared sweep size, at least
        one more than every recorded row, and at least any previously declared batch
        size. Within one sweep (peers declare the same grid) this stays flat at the
        grid size instead of creeping — the declared batch already covers in-flight
        peers; only genuinely new history raises it."""
        return max(int(declared), self.rows + 1, self.max_declared)


def family_trials(root: Path, family: str) -> FamilyTrials:
    """Read one family's :class:`FamilyTrials` from the ledger (BACKLOG "累计 DSR")."""
    df = load_ledger(root)
    if df.empty or "family" not in df.columns:
        return FamilyTrials(0, 0, None)
    fam = df[df["family"] == family]
    if fam.empty:
        return FamilyTrials(0, 0, None)
    n_col = pd.to_numeric(fam.get("n_trials"), errors="coerce").max()
    sharpes = pd.to_numeric(fam.get("sharpe"), errors="coerce").dropna()
    sr_std = float(sharpes.std()) if len(sharpes) >= 5 else None
    return FamilyTrials(len(fam), 0 if pd.isna(n_col) else int(n_col), sr_std)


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
    grouped = df.groupby("family")
    best["n_runs"] = grouped.size().reindex(best["family"]).to_numpy()
    # the multiple-testing memory: what N this family has cumulatively paid for
    cum = {fam: _cumulative_count(sub) for fam, sub in grouped}
    best["cum_trials"] = best["family"].map(cum).to_numpy()
    cols = ["family", "sharpe", "verdict", "blocked_by", "n_trials", "cum_trials", "n_runs"]
    return best[cols].sort_values("sharpe", ascending=False).reset_index(drop=True)
