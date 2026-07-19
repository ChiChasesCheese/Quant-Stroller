"""Git-friendly factor-return store: one append-only CSV per factor.

A factor series is just ``date,ret``, so each canonical id maps to a single small
text file that delta-compresses tightly in git — the same rationale as
:class:`~quant.data.macro.store.MacroStore`. A sidecar ``<id>.meta.json`` records
the *requested* fetch envelope so :func:`quant.data.factors.ingest.load_factors`
serves an already-fetched window zero-network even when its edges fall between the
monthly stamps."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from quant.config import PROJECT_ROOT
from quant.core.clock import require_series_tz_aware
from quant.data.factors.base import FACTOR_COLS, empty_factors


class FactorReturnStore:
    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root else PROJECT_ROOT / "market_data" / "factors"
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, factor_id: str) -> Path:
        return self.root / f"{factor_id}.csv"

    def _meta_path(self, factor_id: str) -> Path:
        return self.root / f"{factor_id}.meta.json"

    def _read_raw(self, factor_id: str) -> pd.DataFrame:
        path = self._path(factor_id)
        if not path.exists():
            return pd.DataFrame(columns=["date", "ret"])
        df = pd.read_csv(path)
        df["date"] = pd.to_datetime(df["date"], utc=True)
        return df

    def write(self, df: pd.DataFrame) -> int:
        if df.empty:
            return 0
        frame = df[FACTOR_COLS].copy()
        frame["date"] = require_series_tz_aware(frame["date"], context="FactorReturnStore.write")
        written = 0
        for factor_id, group in frame.groupby("factor_id"):
            incoming = group[["date", "ret"]].copy()
            existing = self._read_raw(str(factor_id))
            parts = [p for p in (existing, incoming) if not p.empty]
            combined = (
                pd.concat(parts)
                .drop_duplicates(subset=["date"], keep="last")
                .sort_values("date")
                .reset_index(drop=True)
            )
            combined.to_csv(self._path(str(factor_id)), index=False)
            written += len(incoming)
        return written

    def read(
        self,
        factor_ids: list[str],
        start: pd.Timestamp | None = None,
        end: pd.Timestamp | None = None,
    ) -> pd.DataFrame:
        frames = []
        for factor_id in factor_ids:
            raw = self._read_raw(factor_id)
            if raw.empty:
                continue
            raw = raw.assign(factor_id=factor_id)
            if start is not None:
                raw = raw[raw["date"] >= start]
            if end is not None:
                raw = raw[raw["date"] <= end]
            frames.append(raw[FACTOR_COLS])
        if not frames:
            return empty_factors()
        return pd.concat(frames).sort_values(["factor_id", "date"]).reset_index(drop=True)

    def list_factors(self) -> list[str]:
        """All factor ids present in the store (one ``<id>.csv`` per factor), sorted."""
        return sorted(p.stem for p in self.root.glob("*.csv"))

    def coverage(self, factor_id: str) -> tuple[pd.Timestamp | None, pd.Timestamp | None]:
        raw = self._read_raw(factor_id)
        if raw.empty:
            return (None, None)
        return (raw["date"].min(), raw["date"].max())

    def fetched_envelope(self, factor_id: str) -> tuple[pd.Timestamp | None, pd.Timestamp | None]:
        path = self._meta_path(factor_id)
        if not path.exists():
            return (None, None)
        meta = json.loads(path.read_text())
        lo = meta.get("fetched_min")
        hi = meta.get("fetched_max")
        return (
            pd.Timestamp(lo) if lo else None,
            pd.Timestamp(hi) if hi else None,
        )

    def record_fetch(self, factor_id: str, start: pd.Timestamp, end: pd.Timestamp) -> None:
        lo, hi = self.fetched_envelope(factor_id)
        new_lo = min([t for t in (lo, start) if t is not None])
        new_hi = max([t for t in (hi, end) if t is not None])
        self._meta_path(factor_id).write_text(
            json.dumps({"fetched_min": new_lo.isoformat(), "fetched_max": new_hi.isoformat()})
        )
