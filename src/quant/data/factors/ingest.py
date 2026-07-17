"""Cache-first factor-return load — the factor twin of :func:`quant.data.macro.ingest.load_macro`.

``load_factors`` reads what the store already has for each factor and fetches only
the head/tail gap, so repeated research runs reuse the committed
``market_data/factors`` baseline instead of re-pulling the Ken French library.
``factor_panel`` pivots to the wide ``date x factor_id`` return matrix that the
factor-timing engine consumes."""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd
from loguru import logger

from quant.core.clock import to_utc
from quant.data.factors.base import FactorReturnSource
from quant.data.factors.sources.ken_french_src import KenFrenchSource
from quant.data.factors.store import FactorReturnStore


def default_factor_source() -> FactorReturnSource:
    """The Ken French Data Library — free, keyless, the canonical FF factor vendor."""
    return KenFrenchSource()


def load_factors(
    factor_ids: list[str],
    start: datetime,
    end: datetime | None = None,
    source: FactorReturnSource | None = None,
    store: FactorReturnStore | None = None,
) -> pd.DataFrame:
    """Return long-format factor returns for [start, end], fetching only the gaps.

    Coverage is tracked per factor via the store's *requested* envelope, so a
    window whose edges fall between monthly stamps is fetched once then served
    zero-network (the usual "fixed history, append new months" pattern)."""
    end = end or datetime.now(tz=UTC)
    store = store or FactorReturnStore()
    source = source or default_factor_source()
    start_ts = to_utc(pd.Timestamp(start))
    end_ts = to_utc(pd.Timestamp(end))

    for factor_id in factor_ids:
        gaps = _gaps(store.fetched_envelope(factor_id), start_ts, end_ts)
        if not gaps:
            logger.debug("factor cache hit {} {}->{}", factor_id, start_ts.date(), end_ts.date())
            continue
        for lo, hi in gaps:
            logger.info("factor cache miss {}: fetching {}->{}", factor_id, lo.date(), hi.date())
            fetched = source.fetch([factor_id], lo.to_pydatetime(), hi.to_pydatetime())
            if not fetched.empty:
                store.write(fetched)
        store.record_fetch(factor_id, start_ts, end_ts)

    return store.read(factor_ids, start=start_ts, end=end_ts)


def _gaps(
    envelope: tuple[pd.Timestamp | None, pd.Timestamp | None],
    start: pd.Timestamp,
    end: pd.Timestamp,
) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    have_min, have_max = envelope
    if have_min is None or have_max is None:
        return [(start, end)]
    have_min, have_max = to_utc(have_min), to_utc(have_max)
    gaps: list[tuple[pd.Timestamp, pd.Timestamp]] = []
    if start < have_min:
        gaps.append((start, have_min))
    if end > have_max:
        gaps.append((have_max, end))
    return gaps


def factor_panel(
    factor_ids: list[str],
    start: datetime,
    end: datetime | None = None,
    source: FactorReturnSource | None = None,
    store: FactorReturnStore | None = None,
) -> pd.DataFrame:
    """Load and pivot to a wide ``date x factor_id`` decimal-return panel."""
    long = load_factors(factor_ids, start, end, source=source, store=store)
    if long.empty:
        return pd.DataFrame(columns=factor_ids)
    wide = long.pivot(index="date", columns="factor_id", values="ret").sort_index()
    return wide.reindex(columns=factor_ids)
