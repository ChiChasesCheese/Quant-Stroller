"""DuckDB-backed bar storage. One table: bars(symbol, timeframe, ts, ohlcv)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import duckdb
import pandas as pd

from quant.config import settings
from quant.core.symbols import Symbol


class DuckDBStore:
    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path else settings().quant_duckdb_path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._con = duckdb.connect(str(self.path))
        self._init_schema()

    def _init_schema(self) -> None:
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS bars (
                symbol     VARCHAR NOT NULL,
                timeframe  VARCHAR NOT NULL,
                ts         TIMESTAMPTZ NOT NULL,
                open       DOUBLE,
                high       DOUBLE,
                low        DOUBLE,
                close      DOUBLE,
                volume     DOUBLE,
                PRIMARY KEY (symbol, timeframe, ts)
            )
            """
        )
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS fetch_log (
                symbol         VARCHAR NOT NULL,
                timeframe      VARCHAR NOT NULL,
                fetched_start  TIMESTAMPTZ NOT NULL,
                fetched_end    TIMESTAMPTZ NOT NULL,
                PRIMARY KEY (symbol, timeframe)
            )
            """
        )

    def write_bars(self, symbol: Symbol, timeframe: str, df: pd.DataFrame) -> int:
        if df.empty:
            return 0
        records = df.copy()
        records["symbol"] = str(symbol)
        records["timeframe"] = timeframe
        records = records[["symbol", "timeframe", "ts", "open", "high", "low", "close", "volume"]]
        self._con.register("incoming", records)
        self._con.execute(
            """
            INSERT OR REPLACE INTO bars
            SELECT * FROM incoming
            """
        )
        self._con.unregister("incoming")
        return len(records)

    def read_bars(
        self,
        symbol: Symbol,
        timeframe: str,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> pd.DataFrame:
        query = (
            "SELECT ts, open, high, low, close, volume FROM bars WHERE symbol = ? AND timeframe = ?"
        )
        params: list[object] = [str(symbol), timeframe]
        if start is not None:
            query += " AND ts >= ?"
            params.append(start)
        if end is not None:
            query += " AND ts <= ?"
            params.append(end)
        query += " ORDER BY ts"
        df = self._con.execute(query, params).df()
        if not df.empty:
            # DuckDB hands TIMESTAMPTZ back in the local session tz at µs precision;
            # normalize to the repo-wide bars convention (tz-aware UTC, ns) so a store
            # swap can never change what downstream code sees (coverage() already does).
            df["ts"] = pd.to_datetime(df["ts"], utc=True).astype("datetime64[ns, UTC]")
        return df

    def coverage(self, symbol: Symbol, timeframe: str) -> tuple[datetime | None, datetime | None]:
        """Earliest and latest stored ts for (symbol, timeframe); (None, None) if empty.

        Used by incremental ingest to decide which date ranges still need fetching."""
        row = self._con.execute(
            "SELECT min(ts), max(ts) FROM bars WHERE symbol = ? AND timeframe = ?",
            [str(symbol), timeframe],
        ).fetchone()
        if row is None or row[0] is None:
            return (None, None)
        # DuckDB returns TIMESTAMPTZ in the local session tz; normalize to UTC so
        # callers can mix these bounds with UTC datetimes (the repo-wide convention).
        return (row[0].astimezone(UTC), row[1].astimezone(UTC))

    def fetched_envelope(
        self, symbol: Symbol, timeframe: str
    ) -> tuple[datetime | None, datetime | None]:
        """The recorded *requested* span; falls back to data coverage if none logged."""
        row = self._con.execute(
            "SELECT fetched_start, fetched_end FROM fetch_log WHERE symbol = ? AND timeframe = ?",
            [str(symbol), timeframe],
        ).fetchone()
        if row is None or row[0] is None:
            return self.coverage(symbol, timeframe)
        return (row[0].astimezone(UTC), row[1].astimezone(UTC))

    def record_fetch(self, symbol: Symbol, timeframe: str, start: datetime, end: datetime) -> None:
        """Extend the recorded requested envelope to cover [start, end]."""
        lo, hi = self.fetched_envelope(symbol, timeframe)
        lo = start if lo is None else min(lo, start)
        hi = end if hi is None else max(hi, end)
        self._con.execute(
            "INSERT OR REPLACE INTO fetch_log VALUES (?, ?, ?, ?)",
            [str(symbol), timeframe, lo, hi],
        )

    def symbols(self) -> list[str]:
        rows = self._con.execute("SELECT DISTINCT symbol FROM bars ORDER BY symbol").fetchall()
        return [r[0] for r in rows]

    def close(self) -> None:
        self._con.close()

    def __enter__(self) -> DuckDBStore:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
