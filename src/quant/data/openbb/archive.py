"""Idempotent materialization into ``raw/openbb/<provider>/<dataset>/``."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd


def openbb_raw_root(root: str | Path) -> Path:
    return Path(root) / "raw" / "openbb"


def archive_frame(
    df: pd.DataFrame,
    *,
    root: str | Path,
    provider: str,
    dataset: str,
    key: str,
) -> Path:
    """Write ``df`` to ``raw/openbb/<provider>/<dataset>/<key>.parquet`` + manifest line.

    Overwrites the key file (idempotent refresh). Appends one JSON line to
    ``raw/openbb/_state/manifest.jsonl``.
    """
    if df is None or df.empty:
        raise ValueError("refusing to archive empty frame")
    base = openbb_raw_root(root) / provider / dataset
    base.mkdir(parents=True, exist_ok=True)
    path = base / f"{_safe_key(key)}.parquet"
    df.to_parquet(path, index=False)
    state = openbb_raw_root(root) / "_state"
    state.mkdir(parents=True, exist_ok=True)
    rec = {
        "ts": datetime.now(tz=UTC).isoformat(),
        "provider": provider,
        "dataset": dataset,
        "key": key,
        "path": str(path.relative_to(Path(root))),
        "rows": len(df),
    }
    with (state / "manifest.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec) + "\n")
    return path


def _safe_key(key: str) -> str:
    return key.replace("/", "_").replace(" ", "_")
