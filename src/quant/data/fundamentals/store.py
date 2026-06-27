"""Append-only long-format fundamentals store (one parquet file), deduped on the
natural key (ticker, concept, period_end, filed_date) so re-ingesting filings is
idempotent. Incremental: latest_filed() lets callers fetch only newer filings."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

from quant.config import PROJECT_ROOT
from quant.data.fundamentals.base import RECORD_COLS, empty_records

_KEY = ["ticker", "concept", "period_start", "period_end", "filed_date"]


class FundamentalStore:
    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root else PROJECT_ROOT / "data" / "fundamentals"
        self.root.mkdir(parents=True, exist_ok=True)
        self._path = self.root / "facts.parquet"

    def write(self, records: pd.DataFrame) -> int:
        if records.empty:
            return 0
        # Dedup within the batch too: the same fact often appears in two forms filed
        # the same day (8-K earnings release + 10-Q), identical on the natural key.
        incoming = records[RECORD_COLS].drop_duplicates(subset=_KEY, keep="last").copy()
        if self._path.exists():
            combined = (
                pd.concat([pd.read_parquet(self._path), incoming])
                .drop_duplicates(subset=_KEY, keep="last")
                .reset_index(drop=True)
            )
        else:
            combined = incoming.reset_index(drop=True)
        combined.to_parquet(self._path, index=False)
        return len(incoming)

    def read(
        self, tickers: list[str] | None = None, concepts: list[str] | None = None
    ) -> pd.DataFrame:
        if not self._path.exists():
            return empty_records()
        df = pd.read_parquet(self._path)
        if tickers is not None:
            df = df[df["ticker"].isin(tickers)]
        if concepts is not None:
            df = df[df["concept"].isin(concepts)]
        return df.reset_index(drop=True)

    def latest_filed(self) -> datetime | None:
        df = self.read()
        if df.empty:
            return None
        latest: datetime = df["filed_date"].max().to_pydatetime()
        return latest

    def last_filed_by_ticker(self) -> dict[str, datetime]:
        """Per-ticker newest filed_date already stored — drives incremental fetch."""
        df = self.read()
        if df.empty:
            return {}
        grp = df.groupby("ticker")["filed_date"].max()
        return {str(t): v.to_pydatetime() for t, v in grp.items()}
