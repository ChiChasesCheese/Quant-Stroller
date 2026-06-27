"""Cleaned, content-hashed data artifacts. Cleaning happens once here, not per agent.

v1 cleaner = spike-and-reversal removal (kills unadjusted-split corrupt ticks like the
TIE 7213x glitch that manufactured a fake +0.67 Sharpe). Adjusted-close-primary cleaning
(spec section 3.3) is a follow-up that requires exposing v8 ``adjclose`` in YahooChartSource."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


def clean_panel(
    close: pd.DataFrame, *, max_abs_return: float = 0.5, reversal_tol: float = 0.5
) -> tuple[pd.DataFrame, int]:
    """NaN out cells whose daily return spikes > max_abs_return AND reverses next bar
    (data glitch signature). One-way jumps of the same size (real earnings gaps) are kept."""
    rets = close.pct_change(fill_method=None)
    fwd = close.shift(-1) / close - 1.0
    spike = rets.abs() > max_abs_return
    reversal = (np.sign(rets) != np.sign(fwd)) & (fwd.abs() > reversal_tol)
    bad = spike & reversal
    return close.mask(bad), int(bad.to_numpy().sum())


def build_artifact(
    close: pd.DataFrame, *, name: str, root: Path, extra: dict[str, Any] | None = None
) -> dict[str, Any]:
    cleaned, n_removed = clean_panel(close)
    digest = hashlib.sha256(
        pd.util.hash_pandas_object(cleaned.fillna(0.0), index=True).to_numpy().tobytes()
    ).hexdigest()[:16]
    out_dir = Path(root) / name
    out_dir.mkdir(parents=True, exist_ok=True)
    cleaned.to_parquet(out_dir / f"{digest}.parquet")
    manifest = {
        "name": name,
        "version": digest,
        "built": datetime.now(tz=UTC).isoformat(),
        "rows": int(cleaned.shape[0]),
        "cols": int(cleaned.shape[1]),
        "n_removed": n_removed,
        "cleaner": "spike_and_reversal_v1",
        **(extra or {}),
    }
    (out_dir / f"{digest}.manifest.json").write_text(json.dumps(manifest, indent=2))
    return manifest


def load_artifact(name: str, version: str, *, root: Path) -> pd.DataFrame:
    path = Path(root) / name / f"{version}.parquet"
    df = pd.read_parquet(path)
    if not isinstance(df.index, pd.DatetimeIndex):
        df.index = pd.to_datetime(df.index, utc=True)
    return df
