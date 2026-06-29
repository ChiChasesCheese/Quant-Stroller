"""Intraday forward-accumulation routine — grow local intraday depth over time.

The hard limit on intraday research is *history depth*: EODHD's 1m only reaches ~120 days
back, 5m ~600. You can't backfill what the vendor no longer serves, so the only way to get
multi-year intraday depth is to **capture it going forward** — run this on a schedule and
each call appends the newest bars to the (gitignored, local) `IntradayStore`, so coverage
ratchets outward run after run. This is the prerequisite the BACKLOG flags before any serious
intraday alpha work (per-minute is dead to the cost wall; only ≤~1 trade/day candidates have a
chance, and even those need real depth + the gates before they mean anything).

It is thin glue over the cache-first `load_bars`: for each (symbol, timeframe) it requests the
vendor's max retained window and lets `load_bars` fetch only the gap, then reports coverage.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from quant.core.symbols import Symbol
from quant.data.base import DataSource
from quant.data.ingest import load_bars
from quant.data.storage.intraday_store import IntradayStore

# Vendor-retained depth (days) per intraday timeframe — request this far back each run.
_DEFAULT_LOOKBACK: dict[str, int] = {"1m": 110, "5m": 550, "15m": 550, "1h": 2000}


@dataclass
class Coverage:
    symbol: str
    timeframe: str
    start: datetime | None
    end: datetime | None
    rows: int


def accumulate(
    symbols: list[str],
    timeframes: list[str],
    *,
    now: datetime | None = None,
    lookback_days: int | None = None,
    store: IntradayStore | None = None,
    source: DataSource | None = None,
) -> list[Coverage]:
    """Incrementally pull each (symbol, timeframe) into the IntradayStore; report coverage.

    ``now`` defaults to the current time (pass it explicitly for reproducibility/tests).
    ``lookback_days`` overrides the per-timeframe default request window. ``source`` defaults
    to the EODHD intraday adapter (lazy import — only needed for a live pull); inject a fake
    in tests. Re-running later advances each series' coverage end — that is the forward
    accumulation."""
    store = store or IntradayStore()
    now = now or datetime.now(tz=UTC)
    if source is None:
        from quant.data.sources.eodhd_intraday_src import EODHDIntradaySource

        source = EODHDIntradaySource()

    out: list[Coverage] = []
    for sym_str in symbols:
        sym = Symbol.parse(sym_str)
        for tf in timeframes:
            lookback = lookback_days or _DEFAULT_LOOKBACK.get(tf, 110)
            start = now - timedelta(days=lookback)
            load_bars(sym, start=start, end=now, timeframe=tf, source=source, store=store)
            lo, hi = store.coverage(sym, tf)
            rows = store.read_bars(sym, tf).shape[0]
            out.append(Coverage(sym_str, tf, lo, hi, rows))
    return out
