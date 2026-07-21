"""Paper / recorded tick+LOB adapter — replay in-memory frames or on-disk parquet.

Not a live venue feed and never the warehouse SoT. Layout when ``root`` is set::

    <root>/<symbol>/ticks.parquet
    <root>/<symbol>/lob.parquet
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import ClassVar

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.tick.base import LOB_COLS, TICK_COLS, TickLobSource, empty_lob, empty_ticks


def _as_utc(ts: pd.Timestamp) -> pd.Timestamp:
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


def _window(df: pd.DataFrame, start: datetime, end: datetime, cols: list[str]) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(columns=cols)
    out = df.loc[:, cols].copy()
    out["ts"] = pd.to_datetime(out["ts"], utc=True)
    start_ts = _as_utc(pd.Timestamp(start))
    end_ts = _as_utc(pd.Timestamp(end))
    mask = (out["ts"] >= start_ts) & (out["ts"] <= end_ts)
    return out.loc[mask].sort_values("ts").reset_index(drop=True)


class RecordedTickLobSource(TickLobSource):
    """Replay recorded ticks / LOB from dicts or a parquet tree. ``is_sot=False``."""

    name = "recorded"
    is_sot: ClassVar[bool] = False

    def __init__(
        self,
        *,
        ticks: dict[str, pd.DataFrame] | None = None,
        lob: dict[str, pd.DataFrame] | None = None,
        root: Path | str | None = None,
    ) -> None:
        self._ticks = ticks or {}
        self._lob = lob or {}
        self._root = Path(root) if root is not None else None

    def fetch_ticks(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
    ) -> pd.DataFrame:
        frame = self._load(str(symbol), "ticks", TICK_COLS)
        return _window(frame, start, end, TICK_COLS)

    def fetch_lob(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
    ) -> pd.DataFrame:
        frame = self._load(str(symbol), "lob", LOB_COLS)
        return _window(frame, start, end, LOB_COLS)

    def _load(self, key: str, kind: str, cols: list[str]) -> pd.DataFrame:
        mem = self._ticks if kind == "ticks" else self._lob
        if key in mem:
            df = mem[key]
            if df is None or df.empty:
                return empty_ticks() if kind == "ticks" else empty_lob()
            return df
        if self._root is None:
            return empty_ticks() if kind == "ticks" else empty_lob()
        path = self._root / key / f"{kind}.parquet"
        if not path.is_file():
            return empty_ticks() if kind == "ticks" else empty_lob()
        return pd.read_parquet(path)
