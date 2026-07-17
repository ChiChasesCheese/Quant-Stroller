from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd

from quant.data.fundamentals.base import FundamentalSource, empty_records
from quant.data.fundamentals.ingest import load_fundamentals
from quant.data.fundamentals.store import FundamentalStore


def _rec(ticker: str, filed: str) -> dict:  # type: ignore[type-arg]
    return {
        "ticker": ticker,
        "cik": "1",
        "concept": "Assets",
        "period_start": pd.NaT,
        "period_end": pd.Timestamp("2024-03-31", tz="UTC"),
        "filed_date": pd.Timestamp(filed, tz="UTC"),
        "value": 1.0,
        "form": "10-Q",
        "unit": "USD",
    }


class RecordingSource(FundamentalSource):
    name = "recording"

    def __init__(self) -> None:
        self.fetched: list[str] = []

    def fetch(self, tickers, concepts, start=None, end=None):  # type: ignore[no-untyped-def]
        self.fetched.extend(tickers)
        return (
            pd.DataFrame([_rec(t, "2024-05-01") for t in tickers]) if tickers else empty_records()
        )


def test_skips_fresh_refetches_stale(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = FundamentalStore(root=tmp_path)
    today = datetime.now(UTC)
    store.write(
        pd.DataFrame(
            [
                _rec("FRESH", (today - timedelta(days=10)).strftime("%Y-%m-%d")),  # recent → skip
                _rec("STALE", (today - timedelta(days=200)).strftime("%Y-%m-%d")),  # old → refetch
            ]
        )
    )
    src = RecordingSource()
    out = load_fundamentals(
        ["FRESH", "STALE", "NEW"], ["Assets"], source=src, store=store, max_age_days=80
    )
    assert set(src.fetched) == {"STALE", "NEW"}  # FRESH skipped (cache hit)
    assert set(out["ticker"]) == {"FRESH", "STALE", "NEW"}  # all returned from store


def test_all_fresh_no_fetch(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = FundamentalStore(root=tmp_path)
    store.write(pd.DataFrame([_rec("AAA", datetime.now(UTC).strftime("%Y-%m-%d"))]))
    src = RecordingSource()
    load_fundamentals(["AAA"], ["Assets"], source=src, store=store, max_age_days=80)
    assert src.fetched == []  # nothing re-pulled
