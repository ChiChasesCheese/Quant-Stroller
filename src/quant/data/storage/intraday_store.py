"""Local intraday bar store: one partitioned parquet file per symbol+timeframe.

Intraday (1m/5m/1h) is high-volume and binary-friendly, so unlike the daily
``CsvBarStore`` (committed under ``market_data/`` for cross-session inheritance)
this writes parquet under ``data/intraday/`` which is **gitignored** — intraday
data is local-only / forward-accumulated, not inherited across sessions (the
BACKLOG "intraday → R2" plan; a future ``R2ParquetStore`` swaps in behind the
same protocol). Implements the full :class:`~quant.data.storage.base.BarStore`
protocol (``coverage`` / ``read_bars`` / ``write_bars`` / ``fetched_envelope`` /
``record_fetch``), so ``load_bars(..., store=IntradayStore())`` gets cache-first
incremental fetch for free. Append + dedup on ``ts``; a ``meta.json`` sidecar
records the requested fetch envelope so a window whose edges fall outside trading
hours isn't re-fetched."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pandas as pd

from quant.config import PROJECT_ROOT
from quant.core.clock import require_tz_aware
from quant.core.symbols import Symbol

_COLS = ["ts", "open", "high", "low", "close", "volume"]


class IntradayStore:
    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root else PROJECT_ROOT / "data" / "intraday"
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, symbol: Symbol, timeframe: str) -> Path:
        safe_code = symbol.code.replace("/", "_")
        return self.root / symbol.market / symbol.kind / safe_code / timeframe / "bars.parquet"

    def _meta_path(self, symbol: Symbol, timeframe: str) -> Path:
        return self._path(symbol, timeframe).with_name("meta.json")

    def _read_raw(self, path: Path) -> pd.DataFrame:
        df = pd.read_parquet(path)
        df["ts"] = pd.to_datetime(df["ts"], utc=True)
        return df

    def write_bars(self, symbol: Symbol, timeframe: str, df: pd.DataFrame) -> int:
        if df.empty:
            return 0
        path = self._path(symbol, timeframe)
        path.parent.mkdir(parents=True, exist_ok=True)
        incoming = df[_COLS].copy()
        ts = pd.to_datetime(incoming["ts"])
        if ts.dt.tz is None:
            # write-end contract enforcement (qs-eeg): intraday bars persist tz-aware
            # UTC; silently localizing naive minute stamps would bake an ambiguity
            # (13:30 in *which* market?) into the store. Fail loud instead.
            raise TypeError(
                f"IntradayStore.write_bars({symbol}, {timeframe}): `ts` is tz-naive — the "
                "intraday contract is tz-aware UTC. Produce timestamps with "
                "pd.to_datetime(..., utc=True) at the source."
            )
        incoming["ts"] = ts.dt.tz_convert("UTC")
        if path.exists():
            combined = (
                pd.concat([self._read_raw(path), incoming])
                .drop_duplicates(subset=["ts"], keep="last")
                .sort_values("ts")
                .reset_index(drop=True)
            )
        else:
            combined = incoming.sort_values("ts").reset_index(drop=True)
        combined.to_parquet(path, index=False)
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
            require_tz_aware(start, context=f"IntradayStore.read_bars({symbol}) start")
            df = df[df["ts"] >= start]
        if end is not None:
            require_tz_aware(end, context=f"IntradayStore.read_bars({symbol}) end")
            df = df[df["ts"] <= end]
        return df[_COLS].sort_values("ts").reset_index(drop=True)

    def coverage(self, symbol: Symbol, timeframe: str) -> tuple[datetime | None, datetime | None]:
        path = self._path(symbol, timeframe)
        if not path.exists():
            return (None, None)
        df = self._read_raw(path)
        if df.empty:
            return (None, None)
        return (df["ts"].min().to_pydatetime(), df["ts"].max().to_pydatetime())

    def fetched_envelope(
        self, symbol: Symbol, timeframe: str
    ) -> tuple[datetime | None, datetime | None]:
        """The recorded *requested* span; falls back to data coverage if none logged."""
        meta = self._meta_path(symbol, timeframe)
        if not meta.exists():
            return self.coverage(symbol, timeframe)
        rec = json.loads(meta.read_text())
        return (
            datetime.fromisoformat(rec["fetched_start"]),
            datetime.fromisoformat(rec["fetched_end"]),
        )

    def record_fetch(self, symbol: Symbol, timeframe: str, start: datetime, end: datetime) -> None:
        """Extend the recorded requested envelope to cover [start, end]."""
        require_tz_aware(start, context=f"IntradayStore.record_fetch({symbol}) start")
        require_tz_aware(end, context=f"IntradayStore.record_fetch({symbol}) end")
        lo, hi = self.fetched_envelope(symbol, timeframe)
        lo = start if lo is None else min(lo, start)
        hi = end if hi is None else max(hi, end)
        meta = self._meta_path(symbol, timeframe)
        meta.parent.mkdir(parents=True, exist_ok=True)
        meta.write_text(
            json.dumps({"fetched_start": lo.isoformat(), "fetched_end": hi.isoformat()})
        )
