"""Git-friendly macro store: one append-only CSV per series under ``market_data/macro``.

A macro series is just ``date,value``, so each canonical id maps to a single small
text file that delta-compresses tightly in git — the same rationale as
:class:`~quant.data.storage.csv_store.CsvBarStore`. A sidecar ``<id>.meta.json``
records the *requested* fetch envelope so :func:`quant.data.macro.ingest.load_macro`
serves an already-fetched window zero-network even when its edges fall on
non-trading days.

**Vintages (opt-in)**: passing ``vintage="YYYY-MM-DD"`` addresses the series *as
published on that date* (an ALFRED snapshot) — stored in its own
``<id>@<vintage>.csv`` sidecar with its own envelope, never mixed with the
latest-revised default file. Omitting ``vintage`` is byte-identical to the
pre-vintage behavior."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from quant.config import PROJECT_ROOT
from quant.data.macro.base import MACRO_COLS, empty_series


class MacroStore:
    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root else PROJECT_ROOT / "market_data" / "macro"
        self.root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _key(series_id: str, vintage: str | None) -> str:
        return f"{series_id}@{vintage}" if vintage else series_id

    def _path(self, series_id: str, vintage: str | None = None) -> Path:
        return self.root / f"{self._key(series_id, vintage)}.csv"

    def _meta_path(self, series_id: str, vintage: str | None = None) -> Path:
        return self.root / f"{self._key(series_id, vintage)}.meta.json"

    def _read_raw(self, series_id: str, vintage: str | None = None) -> pd.DataFrame:
        path = self._path(series_id, vintage)
        if not path.exists():
            return pd.DataFrame(columns=["date", "value"])
        df = pd.read_csv(path)
        df["date"] = pd.to_datetime(df["date"], utc=True)
        return df

    def write(self, df: pd.DataFrame, vintage: str | None = None) -> int:
        if df.empty:
            return 0
        written = 0
        for series_id, group in df[MACRO_COLS].groupby("series_id"):
            incoming = group[["date", "value"]].copy()
            dates = pd.to_datetime(incoming["date"])
            if dates.dt.tz is None:
                # write-end contract enforcement (qs-eeg): the macro store persists
                # tz-aware UTC dates; silently localizing naive input would hide a
                # producer that dropped its timezone. Fail loud instead.
                raise TypeError(
                    f"MacroStore.write: series {series_id!r} has tz-naive dates — the macro "
                    "contract is tz-aware UTC. Produce dates with "
                    "pd.to_datetime(..., utc=True) at the source instead of relying on "
                    "silent localization here."
                )
            incoming["date"] = dates.dt.tz_convert("UTC")
            existing = self._read_raw(str(series_id), vintage)
            parts = [p for p in (existing, incoming) if not p.empty]
            combined = (
                pd.concat(parts)
                .drop_duplicates(subset=["date"], keep="last")
                .sort_values("date")
                .reset_index(drop=True)
            )
            combined.to_csv(self._path(str(series_id), vintage), index=False)
            written += len(incoming)
        return written

    def read(
        self,
        series_ids: list[str],
        start: pd.Timestamp | None = None,
        end: pd.Timestamp | None = None,
        vintage: str | None = None,
    ) -> pd.DataFrame:
        frames = []
        for series_id in series_ids:
            raw = self._read_raw(series_id, vintage)
            if raw.empty:
                continue
            raw = raw.assign(series_id=series_id)
            if start is not None:
                raw = raw[raw["date"] >= start]
            if end is not None:
                raw = raw[raw["date"] <= end]
            frames.append(raw[MACRO_COLS])
        if not frames:
            return empty_series()
        return pd.concat(frames).sort_values(["series_id", "date"]).reset_index(drop=True)

    def coverage(
        self, series_id: str, vintage: str | None = None
    ) -> tuple[pd.Timestamp | None, pd.Timestamp | None]:
        raw = self._read_raw(series_id, vintage)
        if raw.empty:
            return (None, None)
        return (raw["date"].min(), raw["date"].max())

    def fetched_envelope(
        self, series_id: str, vintage: str | None = None
    ) -> tuple[pd.Timestamp | None, pd.Timestamp | None]:
        path = self._meta_path(series_id, vintage)
        if not path.exists():
            return (None, None)
        meta = json.loads(path.read_text())
        lo = meta.get("fetched_min")
        hi = meta.get("fetched_max")
        return (
            pd.Timestamp(lo) if lo else None,
            pd.Timestamp(hi) if hi else None,
        )

    def record_fetch(
        self,
        series_id: str,
        start: pd.Timestamp,
        end: pd.Timestamp,
        vintage: str | None = None,
    ) -> None:
        lo, hi = self.fetched_envelope(series_id, vintage)
        new_lo = min([t for t in (lo, start) if t is not None])
        new_hi = max([t for t in (hi, end) if t is not None])
        self._meta_path(series_id, vintage).write_text(
            json.dumps({"fetched_min": new_lo.isoformat(), "fetched_max": new_hi.isoformat()})
        )
