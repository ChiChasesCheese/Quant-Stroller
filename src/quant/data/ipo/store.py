"""Append-only IPO-calendar store (one parquet), deduped on (symbol, ipo_date).

Mirrors :class:`quant.data.issuance.store.IssuanceStore` — same shape, same idempotence
contract — so re-archiving a year merges instead of duplicating. The natural key is the
pair, not the ticker alone: a ticker is reused across issuers (``CYT`` was Cytec's before
it was Cyteir's), and collapsing on ticker would drop one of the two listing events.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.config import PROJECT_ROOT
from quant.data.ipo.source import RECORD_COLS, empty_records

_KEY = ["symbol", "ipo_date"]


class IPOCalendarStore:
    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root else PROJECT_ROOT / "data" / "ipo"
        self.root.mkdir(parents=True, exist_ok=True)
        self._path = self.root / "ipo_calendar.parquet"

    @property
    def path(self) -> Path:
        return self._path

    def write(self, records: pd.DataFrame) -> int:
        """Merge a batch in (dedup on the natural key). Returns rows merged."""
        if records.empty:
            return 0
        incoming = records[RECORD_COLS].drop_duplicates(subset=_KEY, keep="last").copy()
        if self._path.exists():
            combined = (
                pd.concat([pd.read_parquet(self._path), incoming])
                .drop_duplicates(subset=_KEY, keep="last")
                .sort_values(_KEY)
                .reset_index(drop=True)
            )
        else:
            combined = incoming.sort_values(_KEY).reset_index(drop=True)
        combined.to_parquet(self._path, index=False)
        return len(incoming)

    def read(self) -> pd.DataFrame:
        if not self._path.exists():
            return empty_records()
        df = pd.read_parquet(self._path)
        return df.sort_values(_KEY).reset_index(drop=True)

    def years(self) -> list[int]:
        """Calendar years already stored — drives incremental archiving."""
        df = self.read()
        if df.empty:
            return []
        return sorted({int(y) for y in df["ipo_date"].dt.year.unique()})
