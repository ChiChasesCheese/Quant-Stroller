"""As-of snapshot store for Google Trends interest.

Trends interest is re-normalized on every pull, so the store keeps **every**
snapshot keyed by ``(keyword, date, as_of)`` and a reader asks for the view that
existed at a point in time. ``read_as_of(keywords, as_of)`` returns, per keyword,
the single snapshot whose pull ``as_of`` is the latest one *on or before* the
requested ``as_of`` — a snapshot pulled later (with its future re-normalization)
is never returned. That is the whole point: it makes "today's normalized series
on history" impossible to read by accident.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.config import PROJECT_ROOT
from quant.data.trends.source import RECORD_COLS, empty_records

_KEY = ["keyword", "date", "as_of"]


class TrendStore:
    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root else PROJECT_ROOT / "data" / "trends"
        self.root.mkdir(parents=True, exist_ok=True)
        self._path = self.root / "trends.parquet"

    def write(self, records: pd.DataFrame) -> int:
        """Merge a snapshot batch in (dedup on keyword x date x as_of). Returns rows written."""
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

    def _all(self) -> pd.DataFrame:
        if not self._path.exists():
            return empty_records()
        return pd.read_parquet(self._path)

    def read_as_of(self, keywords: list[str], as_of: pd.Timestamp) -> pd.DataFrame:
        """Wide ``date x keyword`` interest as it was knowable at ``as_of``.

        For each keyword, pick the snapshot with the greatest ``as_of`` that is
        ``<= `` the requested ``as_of`` (a later pull's re-normalized values are
        *not* visible yet), then pivot that snapshot to a date-indexed column.
        Keywords with no snapshot on or before ``as_of`` are simply absent.
        """
        df = self._all()
        if df.empty:
            return pd.DataFrame()
        as_of = _utc(as_of)
        df = df[df["keyword"].isin(keywords) & (df["as_of"] <= as_of)]
        if df.empty:
            return pd.DataFrame()
        # per keyword, keep only rows from that keyword's latest visible snapshot
        winners = df.groupby("keyword")["as_of"].transform("max")
        latest = df[df["as_of"] == winners]
        wide = latest.pivot_table(index="date", columns="keyword", values="interest")
        return wide.sort_index().reindex(columns=[k for k in keywords if k in wide.columns])

    def latest_as_of(self, keyword: str | None = None) -> pd.Timestamp | None:
        """Newest pull date stored (optionally for one keyword) — drives incremental pulls."""
        df = self._all()
        if keyword is not None:
            df = df[df["keyword"] == keyword]
        if df.empty:
            return None
        ts: pd.Timestamp = df["as_of"].max()
        return ts


def _utc(ts: pd.Timestamp) -> pd.Timestamp:
    out = pd.Timestamp(ts)
    return out.tz_localize("UTC") if out.tzinfo is None else out
