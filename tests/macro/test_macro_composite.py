"""CompositeMacroSource: primary first, fallback fills only the missing series."""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd

from quant.data.macro.base import MacroSource, empty_series
from quant.data.macro.sources.composite import CompositeMacroSource

_START = datetime(2024, 6, 1, tzinfo=UTC)
_END = datetime(2024, 6, 10, tzinfo=UTC)


class _Fixed(MacroSource):
    """A stub source that returns canned rows for a fixed set of series ids."""

    def __init__(self, name: str, available: dict[str, float]) -> None:
        self.name = name
        self.available = available
        self.requested: list[str] = []

    def fetch(self, series_ids: list[str], start: datetime, end: datetime) -> pd.DataFrame:
        self.requested = list(series_ids)
        rows = [
            {"series_id": sid, "date": pd.Timestamp("2024-06-03", tz="UTC"), "value": v}
            for sid, v in self.available.items()
            if sid in series_ids
        ]
        return pd.DataFrame(rows) if rows else empty_series()


def test_fallback_fills_only_missing() -> None:
    primary = _Fixed("eodhd", {"UST10Y": 4.4})
    fallback = _Fixed("yahoo", {"UST10Y": 4.39, "VIX": 13.0})
    df = CompositeMacroSource(primary, fallback).fetch(["UST10Y", "VIX"], _START, _END)
    assert set(df["series_id"]) == {"UST10Y", "VIX"}
    # primary wins for UST10Y; fallback only asked for the gap (VIX)
    assert df.set_index("series_id").loc["UST10Y", "value"] == 4.4
    assert fallback.requested == ["VIX"]


def test_all_from_fallback_when_primary_empty() -> None:
    primary = _Fixed("eodhd", {})  # e.g. no key / all forbidden
    fallback = _Fixed("yahoo", {"UST10Y": 4.39, "VIX": 13.0})
    df = CompositeMacroSource(primary, fallback).fetch(["UST10Y", "VIX"], _START, _END)
    assert set(df["series_id"]) == {"UST10Y", "VIX"}


def test_no_fallback_call_when_primary_complete() -> None:
    primary = _Fixed("eodhd", {"UST10Y": 4.4, "VIX": 13.1})
    fallback = _Fixed("yahoo", {"UST10Y": 4.39, "VIX": 13.0})
    CompositeMacroSource(primary, fallback).fetch(["UST10Y", "VIX"], _START, _END)
    assert fallback.requested == []  # never queried — primary covered everything
