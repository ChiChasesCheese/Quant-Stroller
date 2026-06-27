"""Git-friendly CSV bar archive: one append-only file per symbol+timeframe.

Unlike ParquetStore (binary — great locally but bloats git history because git
can't delta-compress it), this writes plain CSV under a *tracked* path, so a
cross-run ``data-cache`` branch can persist market data between ephemeral cloud
runs. Append-only text delta-compresses tightly in git packfiles, so a full
daily universe stays a few MB packed even with history. Implements the
:class:`~quant.data.storage.base.BarStore` interface, so ``load_bars`` can use
it as a drop-in incremental backend."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

from quant.config import PROJECT_ROOT
from quant.core.symbols import Symbol

_COLS = ["ts", "open", "high", "low", "close", "volume"]


class CsvBarStore:
    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root else PROJECT_ROOT / "market_data"
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, symbol: Symbol, timeframe: str) -> Path:
        safe_code = symbol.code.replace("/", "_")
        return self.root / symbol.market / symbol.kind / safe_code / timeframe / "bars.csv"

    def _read_raw(self, path: Path) -> pd.DataFrame:
        df = pd.read_csv(path)
        df["ts"] = pd.to_datetime(df["ts"], utc=True)
        return df

    def write_bars(self, symbol: Symbol, timeframe: str, df: pd.DataFrame) -> int:
        if df.empty:
            return 0
        path = self._path(symbol, timeframe)
        path.parent.mkdir(parents=True, exist_ok=True)
        incoming = df[_COLS].copy()
        if path.exists():
            combined = (
                pd.concat([self._read_raw(path), incoming])
                .drop_duplicates(subset=["ts"], keep="last")
                .sort_values("ts")
                .reset_index(drop=True)
            )
        else:
            combined = incoming.sort_values("ts").reset_index(drop=True)
        combined.to_csv(path, index=False)
        return len(incoming)

    def read_bars(
        self,
        symbol: Symbol,
        timeframe: str,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> pd.DataFrame:
        path = self._path(symbol, timeframe)
        if not path.exists():
            return pd.DataFrame(columns=_COLS)
        df = self._read_raw(path)
        if start is not None:
            df = df[df["ts"] >= start]
        if end is not None:
            df = df[df["ts"] <= end]
        return df[_COLS].sort_values("ts").reset_index(drop=True)

    def coverage(
        self, symbol: Symbol, timeframe: str
    ) -> tuple[datetime | None, datetime | None]:
        path = self._path(symbol, timeframe)
        if not path.exists():
            return (None, None)
        df = self._read_raw(path)
        if df.empty:
            return (None, None)
        return (df["ts"].min().to_pydatetime(), df["ts"].max().to_pydatetime())
