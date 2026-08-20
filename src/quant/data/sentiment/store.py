"""Git-friendly sentiment store: one append-only CSV per series under
``market_data/sentiment``.

A sentiment series is just ``date,value``, so each canonical id maps to a single
small text file that delta-compresses tightly in git - identical rationale and
mechanics to :class:`quant.data.macro.store.MacroStore`. A sidecar
``<id>.meta.json`` records the *requested* fetch envelope so
:func:`quant.data.sentiment.ingest.load_sentiment` serves an already-fetched
window zero-network even when its edges fall on non-publishing days."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from quant.config import PROJECT_ROOT
from quant.data.sentiment.sources.alt_me_fng_src import SENTIMENT_COLS, empty_series


class SentimentStore:
    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root else PROJECT_ROOT / "market_data" / "sentiment"
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, series_id: str) -> Path:
        return self.root / f"{series_id}.csv"

    def _meta_path(self, series_id: str) -> Path:
        return self.root / f"{series_id}.meta.json"

    def _read_raw(self, series_id: str) -> pd.DataFrame:
        path = self._path(series_id)
        if not path.exists():
            return pd.DataFrame(columns=["date", "value"])
        df = pd.read_csv(path)
        df["date"] = pd.to_datetime(df["date"], utc=True)
        return df

    def write(self, df: pd.DataFrame) -> int:
        if df.empty:
            return 0
        written = 0
        for series_id, group in df[SENTIMENT_COLS].groupby("series_id"):
            incoming = group[["date", "value"]].copy()
            incoming["date"] = pd.to_datetime(incoming["date"], utc=True)
            existing = self._read_raw(str(series_id))
            parts = [p for p in (existing, incoming) if not p.empty]
            combined = (
                pd.concat(parts)
                .drop_duplicates(subset=["date"], keep="last")
                .sort_values("date")
                .reset_index(drop=True)
            )
            combined.to_csv(self._path(str(series_id)), index=False)
            written += len(incoming)
        return written

    def read(
        self,
        series_ids: list[str],
        start: pd.Timestamp | None = None,
        end: pd.Timestamp | None = None,
    ) -> pd.DataFrame:
        frames = []
        for series_id in series_ids:
            raw = self._read_raw(series_id)
            if raw.empty:
                continue
            raw = raw.assign(series_id=series_id)
            if start is not None:
                raw = raw[raw["date"] >= start]
            if end is not None:
                raw = raw[raw["date"] <= end]
            frames.append(raw[SENTIMENT_COLS])
        if not frames:
            return empty_series()
        return pd.concat(frames).sort_values(["series_id", "date"]).reset_index(drop=True)

    def coverage(self, series_id: str) -> tuple[pd.Timestamp | None, pd.Timestamp | None]:
        raw = self._read_raw(series_id)
        if raw.empty:
            return (None, None)
        return (raw["date"].min(), raw["date"].max())

    def fetched_envelope(self, series_id: str) -> tuple[pd.Timestamp | None, pd.Timestamp | None]:
        path = self._meta_path(series_id)
        if not path.exists():
            return (None, None)
        meta = json.loads(path.read_text())
        lo = meta.get("fetched_min")
        hi = meta.get("fetched_max")
        return (
            pd.Timestamp(lo) if lo else None,
            pd.Timestamp(hi) if hi else None,
        )

    def record_fetch(self, series_id: str, start: pd.Timestamp, end: pd.Timestamp) -> None:
        lo, hi = self.fetched_envelope(series_id)
        new_lo = min([t for t in (lo, start) if t is not None])
        new_hi = max([t for t in (hi, end) if t is not None])
        self._meta_path(series_id).write_text(
            json.dumps({"fetched_min": new_lo.isoformat(), "fetched_max": new_hi.isoformat()})
        )
