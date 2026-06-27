"""Incremental fundamentals ingest — cache-first.

companyfacts has no server-side "since" filter (it returns a company's full history),
so incrementality lives here: skip any ticker whose newest stored filing is recent
enough that no new periodic report is due yet, fetch only the rest, and let the store
dedup. Re-running over the same universe re-downloads nothing within the window."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd

from quant.data.fundamentals.base import FundamentalSource
from quant.data.fundamentals.store import FundamentalStore


def load_fundamentals(
    tickers: list[str],
    concepts: list[str],
    *,
    source: FundamentalSource,
    store: FundamentalStore,
    max_age_days: int = 80,
) -> pd.DataFrame:
    """Return PIT records for tickers/concepts, fetching only stale/missing tickers.

    A ticker is fetched when it has no stored data or its newest filing predates
    `now - max_age_days` (a new 10-Q/10-K may have dropped). 80 days < the ~90-day
    quarterly cadence, so a freshly-ingested universe is skipped on re-runs."""
    last = store.last_filed_by_ticker()
    cutoff = datetime.now(UTC) - timedelta(days=max_age_days)
    stale = [t for t in tickers if last.get(t) is None or last[t] < cutoff]
    if stale:
        store.write(source.fetch(stale, concepts))
    return store.read(tickers=tickers, concepts=concepts)
