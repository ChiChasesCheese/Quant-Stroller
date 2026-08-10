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
from quant.core.clock import require_series_tz_aware
from quant.data.macro.base import MACRO_COLS, empty_series


class MacroStore:
    """Per-series CSV store rooted at a **repo-anchored** directory.

    **A relative ``root`` resolves against ``PROJECT_ROOT``** (qs-e1nu.31), not against whichever
    directory the process was launched from. The only relative root anyone writes is
    ``"market_data/macro"`` — i.e. *the committed store* — and the launch directory is not part of
    that address. Measured cost of the cwd-anchored version it replaces: ``run_experiment`` from
    any other directory silently ``mkdir``'d an empty store there, ``load_macro`` filled it **from
    a vendor**, and every Sharpe moved (qs-e1nu.14 measured the financing mean ``0.005739`` ->
    ``0.000555`` over a 2010-2019 business-day calendar; the golden panel's own 2516-trading-day
    index reads ``0.005734``, which is what ``test_baseline_golden.py`` pins — quote either number
    with the index it belongs to) while ``short_rate_series`` still labelled the result
    ``"ust3m"``. A scratch or fixture store passes an **absolute** path (``tmp_path``,
    ``Path(__file__).parent / ...``), which is what every such caller in this repo already does.

    ``PROJECT_ROOT`` is *not* unconditionally cwd-independent, so neither is this anchoring:
    :func:`quant.config._resolve_project_root` falls back to ``Path.cwd()`` when the package is
    **pip-installed** and ``parents[2]`` holds no repo markers. On such a host a foreign cwd still
    yields an empty store — but the verdict-path read is now ``offline``, so it degrades to the
    ``"default"`` 4% fallback under a label that says ``default``, instead of silently refetching
    under ``"ust3m"``. Anchoring removes the footgun in a source checkout; ``offline`` removes the
    *silent* half of it everywhere.

    Constructing a store also **touches no filesystem**: the root is created on the first write
    (:meth:`write` / :meth:`record_fetch`), so a read-only or off-host caller — ``quant.web``
    listing datasets, an offline ``short_rate_series`` — cannot leave a directory behind in
    somebody else's tree just by asking whether the store has anything.
    """

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = self._resolve_root(root)

    @staticmethod
    def _resolve_root(root: Path | str | None) -> Path:
        if not root:
            return PROJECT_ROOT / "market_data" / "macro"
        path = Path(root)
        return path if path.is_absolute() else PROJECT_ROOT / path

    def _ensure_root(self) -> None:
        """Create the store directory. Called from write paths **only** — see the class docstring."""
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
        # write-end contract enforcement (qs-eeg), frame-level so a violation is
        # rejected before ANY series persists (no partial-write window).
        frame = df[MACRO_COLS].copy()
        frame["date"] = require_series_tz_aware(frame["date"], context="MacroStore.write")
        self._ensure_root()
        written = 0
        for series_id, group in frame.groupby("series_id"):
            incoming = group[["date", "value"]].copy()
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
        self._ensure_root()
        self._meta_path(series_id, vintage).write_text(
            json.dumps({"fetched_min": new_lo.isoformat(), "fetched_max": new_hi.isoformat()})
        )
