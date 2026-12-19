"""The only reader of the Polymarket raw zone (layer discipline: raw paths are touched only in the
quant.data layer).

Layout, written by ``scripts/polymarket_archive.py``:
  <root>/raw/polymarket/markets.parquet            full market snapshot
  <root>/raw/polymarket/prices/<token_id>.parquet  [ts, price] (YES token)
Root resolution reuses :func:`quant.data.raw.raw_root`."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.data.raw import raw_root


def _base(root: Path | str | None) -> Path:
    return raw_root(root) / "raw" / "polymarket"


def raw_markets(root: Path | str | None = None) -> pd.DataFrame:
    f = _base(root) / "markets.parquet"
    if not f.exists():
        raise FileNotFoundError(f"{f} missing — run scripts/polymarket_archive.py markets tier")
    return pd.read_parquet(f)


def raw_prices(token_id: str, root: Path | str | None = None) -> pd.DataFrame:
    f = _base(root) / "prices" / f"{token_id}.parquet"
    if not f.exists():
        return pd.DataFrame(columns=["ts", "price"])
    return pd.read_parquet(f)
