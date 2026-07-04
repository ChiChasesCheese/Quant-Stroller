"""Append-only experiment ledger: one parquet file per run, DuckDB read-only query."""

from __future__ import annotations

import math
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


def cumulative_trials(family: str, *, root: Path, exclude_sweep: str | None = None) -> int:
    """The family's cumulative trial count so far — the cross-round N behind Deflated Sharpe.

    Accumulation rule: ``max(number of ledger rows for the family, largest n_trials recorded
    on any of its rows)``. Each row is one executed trial; but a row's recorded ``n_trials``
    is the *cumulative* N that run was charged (a sweep charges its whole grid up front), so
    a family whose search was bigger than its row count (aborted sweep, trials tried
    off-ledger) keeps the larger figure. The ledger is append-only, so both terms — and hence
    the effective N — never decrease as research on a direction accumulates.

    ``exclude_sweep`` drops rows tagged with that ``sweep_id``: a sweep already charges its
    full grid size to every combo, so the rows it records mid-sweep must not double-charge
    later combos of the same sweep."""
    rows = _family_rows(load_ledger(root), family, exclude_sweep=exclude_sweep)
    if rows.empty:
        return 0
    n_rows = len(rows)
    if "n_trials" not in rows.columns:
        return n_rows
    recorded = pd.to_numeric(rows["n_trials"], errors="coerce").max()
    return max(n_rows, int(recorded)) if pd.notna(recorded) else n_rows


def family_sharpe_std(
    family: str, *, root: Path, min_runs: int = 5, exclude_sweep: str | None = None
) -> float | None:
    """Measured std of the family's historical Sharpes — the empirical ``trials_sr_std``.

    With enough runs on the ledger the dispersion behind ``expected_max_sharpe`` no longer
    needs the null approximation: this is the sample std (ddof=1) of the family's recorded
    Sharpes. Returns ``None`` — caller falls back to the null approximation — when there are
    fewer than ``min_runs`` usable rows, or the history is degenerate (zero / non-finite
    std, which would collapse the DSR benchmark). ``exclude_sweep`` mirrors
    :func:`cumulative_trials`: the current sweep's own rows are not history."""
    rows = _family_rows(load_ledger(root), family, exclude_sweep=exclude_sweep)
    if rows.empty or "sharpe" not in rows.columns:
        return None
    sharpes = pd.to_numeric(rows["sharpe"], errors="coerce").dropna()
    if len(sharpes) < min_runs:
        return None
    sd = float(sharpes.std(ddof=1))
    return sd if math.isfinite(sd) and sd > 1e-9 else None  # eps: identical Sharpes -> ~1e-17


def _family_rows(
    df: pd.DataFrame, family: str, *, exclude_sweep: str | None = None
) -> pd.DataFrame:
    if df.empty or "family" not in df.columns:
        return pd.DataFrame()
    rows = df[df["family"] == family]
    if exclude_sweep is not None and "sweep_id" in rows.columns:
        rows = rows[rows["sweep_id"] != exclude_sweep]  # NaN != id keeps untagged rows
    return rows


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

    ``cum_trials`` is the family's cumulative trial charge — ``max(row count, largest
    recorded n_trials)``, the same accumulation rule :func:`cumulative_trials` charges the
    harness by — and ``dsr_prob`` is the DSR probability recorded for the family's best run
    (NaN for legacy rows that predate the column). 累计 N + 当前 DSR, per family.

    Reading it top-to-bottom is the multiple-testing reality made visible — how many distinct
    families were tried and how few cleared the gates (the N behind the Deflated Sharpe)."""
    if ledger.empty:
        return ledger
    df = ledger.copy()
    df["blocked_by"] = df.apply(_blocked_by, axis=1)
    if "dsr_prob" not in df.columns:  # ledgers written before the column existed
        df["dsr_prob"] = float("nan")
    best = df.loc[df.groupby("family")["sharpe"].idxmax()].copy()
    grp = df.groupby("family")
    n_runs = grp.size()
    max_charge = pd.to_numeric(df["n_trials"], errors="coerce").groupby(df["family"]).max()
    cum_trials = pd.concat([n_runs, max_charge], axis=1).max(axis=1).astype(int)
    best["n_runs"] = n_runs.reindex(best["family"]).to_numpy()
    best["cum_trials"] = cum_trials.reindex(best["family"]).to_numpy()
    cols = ["family", "sharpe", "verdict", "blocked_by", "dsr_prob", "cum_trials", "n_runs"]
    return best[cols].sort_values("sharpe", ascending=False).reset_index(drop=True)
