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
    return duckdb.sql(f"SELECT * FROM read_parquet('{glob}')").df()
