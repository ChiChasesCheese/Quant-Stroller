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
    close: pd.DataFrame,
    *,
    hard_return: float = 1.0,
    max_hard_per_ticker: int = 2,
    max_abs_return: float = 0.5,
    reversal_tol: float = 0.5,
) -> tuple[pd.DataFrame, int, list[str]]:
    """Remove corrupt data from a wide close panel. Three mechanisms, evidence-driven:

    1. **Drop a whole ticker** if it has >= ``max_hard_per_ticker`` bars with |daily return|
       > ``hard_return`` (default 100%). A real stock essentially never doubles in a day, let
       alone repeatedly — that's the signature of a garbage feed (Yahoo returns junk for some
       delisted names: a "stock" at $30,000, or 1.4 -> 10100 -> 9900). NOT unadjusted splits —
       Yahoo's close is already split-adjusted.
    2. **NaN isolated impossible bars** (a single |ret| > ``hard_return``) on otherwise-clean
       tickers — a one-off bad tick.
    3. **NaN spike-and-reversal** transient ticks (|ret| > ``max_abs_return`` that reverses next
       bar). Real one-way crisis moves (50-90%, no reversal) are KEPT — they're not corruption.

    Returns ``(cleaned, n_cells_nan'd, dropped_tickers)``."""
    rets = close.pct_change(fill_method=None)
    hard = rets.abs() > hard_return
    per_ticker = hard.sum()
    dropped = sorted(str(t) for t in per_ticker[per_ticker >= max_hard_per_ticker].index)

    out = close.copy()
    if dropped:
        out[dropped] = np.nan  # 1. whole-ticker garbage

    isolated = hard.copy()
    if dropped:
        isolated[dropped] = False
    out = out.mask(isolated)  # 2. isolated impossible bar

    fwd = close.shift(-1) / close - 1.0
    spike = rets.abs() > max_abs_return
    reversal = (np.sign(rets) != np.sign(fwd)) & (fwd.abs() > reversal_tol)
    sr = spike & reversal
    if dropped:
        sr[dropped] = False
    out = out.mask(sr)  # 3. spike-and-reversal transient

    n_removed = int(out.isna().to_numpy().sum() - close.isna().to_numpy().sum())
    return out, n_removed, dropped


def build_artifact(
    close: pd.DataFrame, *, name: str, root: Path, extra: dict[str, Any] | None = None
) -> dict[str, Any]:
    cleaned, n_removed, dropped = clean_panel(close)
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
        "dropped_tickers": dropped,
        "cleaner": "robust_v2",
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
