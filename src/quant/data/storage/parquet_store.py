"""Parquet-backed long-term archive. Partitioned by market/kind/symbol/timeframe."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.config import settings
from quant.core.symbols import Symbol


class ParquetStore:
    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root else settings().quant_data_dir / "parquet"
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, symbol: Symbol, timeframe: str) -> Path:
        safe_code = symbol.code.replace("/", "_")
        return (
            self.root
            / symbol.market
            / symbol.kind
            / safe_code
            / timeframe
            / "bars.parquet"
        )

    def write_bars(self, symbol: Symbol, timeframe: str, df: pd.DataFrame) -> Path:
        path = self._path(symbol, timeframe)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            existing = pd.read_parquet(path)
            combined = (
                pd.concat([existing, df])
                .drop_duplicates(subset=["ts"], keep="last")
                .sort_values("ts")
                .reset_index(drop=True)
            )
        else:
            combined = df
        combined.to_parquet(path, index=False)
        return path

    def read_bars(self, symbol: Symbol, timeframe: str) -> pd.DataFrame:
        path = self._path(symbol, timeframe)
        if not path.exists():
            return pd.DataFrame(columns=["ts", "open", "high", "low", "close", "volume"])
        return pd.read_parquet(path)
