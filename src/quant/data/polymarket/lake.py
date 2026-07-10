"""Polymarket L0 lake 的唯一 reader(层纪律:L0 路径只在 quant.data 层触碰)。

布局由 ``scripts/polymarket_archive.py`` 写入:
  <root>/raw/polymarket/markets.parquet            全量市场快照
  <root>/raw/polymarket/prices/<token_id>.parquet  [ts, price](YES token)
root 解析复用 :func:`quant.data.lake.lake_root`。"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.data.lake import lake_root


def _base(root: Path | str | None) -> Path:
    return lake_root(root) / "raw" / "polymarket"


def lake_markets(root: Path | str | None = None) -> pd.DataFrame:
    f = _base(root) / "markets.parquet"
    if not f.exists():
        raise FileNotFoundError(f"{f} missing — run scripts/polymarket_archive.py markets tier")
    return pd.read_parquet(f)


def lake_prices(token_id: str, root: Path | str | None = None) -> pd.DataFrame:
    f = _base(root) / "prices" / f"{token_id}.parquet"
    if not f.exists():
        return pd.DataFrame(columns=["ts", "price"])
    return pd.read_parquet(f)
