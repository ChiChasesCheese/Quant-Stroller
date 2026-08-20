"""Append-only new-issuance store (one parquet file), deduped on the accession
key so re-ingesting a quarter is idempotent."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.config import PROJECT_ROOT
from quant.data.issuance.source import RECORD_COLS, empty_records

_KEY = ["accession"]  # one dissemination = one accession = one row


class IssuanceStore:
    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root else PROJECT_ROOT / "data" / "issuance"
        self.root.mkdir(parents=True, exist_ok=True)
        self._path = self.root / "issuance.parquet"

    def write(self, records: pd.DataFrame) -> int:
        """Merge a batch in (dedup on accession). Returns rows written."""
        if records.empty:
            return 0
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

    def read(self, forms: frozenset[str] | None = None) -> pd.DataFrame:
        if not self._path.exists():
            return empty_records()
        df = pd.read_parquet(self._path)
        if forms is not None:
            df = df[df["form_type"].isin(forms)]
        return df.reset_index(drop=True)

    def latest_filing(self) -> pd.Timestamp | None:
        """Newest stored filing_date — drives incremental (which quarters to refetch)."""
        df = self.read()
        if df.empty:
            return None
        ts: pd.Timestamp = df["filing_date"].max()
        return ts
