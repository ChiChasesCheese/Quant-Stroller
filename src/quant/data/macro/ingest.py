"""Cache-first macro load — the macro twin of :func:`quant.data.ingest.load_bars`.

``load_macro`` reads what the store already has for each series and fetches only
the head/tail gap, so repeated research runs reuse the committed
``market_data/macro`` baseline instead of re-pulling. The default source is
EODHD primary with a free Yahoo fallback (:class:`CompositeMacroSource`)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime

import pandas as pd
from loguru import logger

from quant.core.clock import to_utc
from quant.data.macro.base import MacroSource
from quant.data.macro.sources.cboe_src import CBOEIndexSource
from quant.data.macro.sources.cboe_volume_src import CBOEVolumeSource
from quant.data.macro.sources.cme_volume_src import CMEVolumeSource
from quant.data.macro.sources.composite import CompositeMacroSource
from quant.data.macro.sources.dbnomics_src import DBnomicsSource
from quant.data.macro.sources.defillama_src import DefiLlamaStablecoinSource
from quant.data.macro.sources.deribit_src import DeribitVolSource
from quant.data.macro.sources.eastmoney_src import EastmoneyMacroSource
from quant.data.macro.sources.eodhd_src import EODHDMacroSource
from quant.data.macro.sources.fred_csv_src import FredCsvMacroSource
from quant.data.macro.sources.okx_stat_src import OKXContractStatSource
from quant.data.macro.sources.okx_structure_src import OKXStructureSource
from quant.data.macro.sources.polymarket_src import PolymarketFedSource
from quant.data.macro.sources.structure_ratio_src import USStructureRatioSource
from quant.data.macro.sources.yahoo_src import YahooMacroSource
from quant.data.macro.store import MacroStore


def default_macro_source() -> MacroSource:
    """Free-vendor chain: structure ratios + EODHD -> CBOE -> Deribit -> Yahoo.

    Structure-ratio adapters (CBOE volume/PCR, CME ES volume, OKX perp/spot,
    US deriv/spot) sit first so regime features resolve without touching price
    vendors. CBOE index source still serves VIX9D/3M/6M/VVIX; Deribit DVOL;
    Yahoo fills residual prices/DXY/FX. Each source skips ids it doesn't own."""
    structure = CompositeMacroSource(
        CBOEVolumeSource(),
        CompositeMacroSource(
            CMEVolumeSource(),
            CompositeMacroSource(OKXStructureSource(), USStructureRatioSource()),
        ),
    )
    classic = CompositeMacroSource(
        EODHDMacroSource(),
        CompositeMacroSource(
            CBOEIndexSource(), CompositeMacroSource(DeribitVolSource(), YahooMacroSource())
        ),
    )
    # macroflow axis (spec 2026-08-23): keyless FRED latest, DBnomics (ECB/NBS/IMF),
    # DefiLlama stablecoins, OKX contract stats, Polymarket FOMC stitch. Each owns only
    # the catalog ids carrying its vendor field, so ordering among them is immaterial;
    # FRED sits *after* EODHD/Yahoo so price/rate ids keep their historical vendor.
    flow = CompositeMacroSource(
        FredCsvMacroSource(),
        CompositeMacroSource(
            CompositeMacroSource(EastmoneyMacroSource(), DBnomicsSource()),
            CompositeMacroSource(
                DefiLlamaStablecoinSource(),
                CompositeMacroSource(OKXContractStatSource(), PolymarketFedSource()),
            ),
        ),
    )
    return CompositeMacroSource(structure, CompositeMacroSource(classic, flow))


def load_macro(
    series_ids: list[str],
    start: datetime,
    end: datetime | None = None,
    source: MacroSource | None = None,
    store: MacroStore | None = None,
    vintage: str | None = None,
    offline: bool = False,
) -> pd.DataFrame:
    """Return long-format macro records for [start, end], fetching only the gaps.

    Coverage is tracked per series via the store's *requested* envelope, so a
    window whose edges fall on weekends/holidays is fetched once then served
    zero-network. Assumes each series is extended monotonically outward (the
    usual "fixed history, append new days" pattern).

    ``offline=True`` serves **only** what the store already holds: no source is
    constructed, no gap is fetched, and no fetch envelope is recorded (recording
    one would mark an unfetched window as covered for the next online caller).
    That is the right mode for anything on a *verdict* path — a number that a
    vendor may or may not have answered is not reproducible, and the caller that
    made this an explicit mode was ``short_rate_series``, which charged financing
    off a silently refetched series (qs-e1nu.31). Passing ``source`` with
    ``offline=True`` is a contradiction and raises.

    ``vintage="YYYY-MM-DD"`` (opt-in) returns the series *as published on that
    date* — a true point-in-time snapshot: the default source becomes ALFRED
    (:class:`AlfredVintageSource`) and the cache is keyed per vintage
    (``<id>@<vintage>.csv``), never mixing with the latest-revised default."""
    if offline and source is not None:
        raise ValueError(
            "load_macro(offline=True) never fetches, so `source` cannot be honoured — "
            "drop one of the two"
        )
    end = end or datetime.now(tz=UTC)
    store = store or MacroStore()
    # normalize to UTC: the store's fetched envelope is tz-aware, while CLI/callers
    # routinely pass naive dates ("2004-01-01") — comparing the two raises TypeError.
    start_ts = to_utc(pd.Timestamp(start))
    end_ts = to_utc(pd.Timestamp(end))

    if not offline:
        if source is None:
            if vintage is not None:
                from quant.data.macro.sources.alfred_src import AlfredVintageSource

                source = AlfredVintageSource(vintage=vintage)
            else:
                source = default_macro_source()
        for series_id in series_ids:
            gaps = _gaps(store.fetched_envelope(series_id, vintage), start_ts, end_ts)
            if not gaps:
                logger.debug("macro cache hit {} {}->{}", series_id, start_ts.date(), end_ts.date())
                continue
            for lo, hi in gaps:
                logger.info("macro cache miss {}: fetching {}->{}", series_id, lo.date(), hi.date())
                fetched = source.fetch([series_id], lo.to_pydatetime(), hi.to_pydatetime())
                if not fetched.empty:
                    store.write(fetched, vintage)
            store.record_fetch(series_id, start_ts, end_ts, vintage)

    return store.read(series_ids, start=start_ts, end=end_ts, vintage=vintage)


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


def macro_panel(
    series_ids: list[str],
    start: datetime,
    end: datetime | None = None,
    source: MacroSource | None = None,
    store: MacroStore | None = None,
    offline: bool = False,
) -> pd.DataFrame:
    """Convenience: load and pivot to a wide ``date x series_id`` value panel.

    ``offline=True`` forwards to :func:`load_macro` — cache-only, zero-network."""
    long = load_macro(series_ids, start, end, source=source, store=store, offline=offline)
    if long.empty:
        return pd.DataFrame(columns=series_ids)
    wide = long.pivot(index="date", columns="series_id", values="value").sort_index()
    return wide.reindex(columns=series_ids)


def macro_pit_panel(
    series: pd.DataFrame,
    dates: pd.DatetimeIndex,
    *,
    lag_days: int = 1,
    lags: Mapping[str, int] | None = None,
) -> pd.DataFrame:
    """PIT-align a wide ``date x series_id`` macro frame onto a trading-date axis.

    Each observation for date ``d`` is visible only from its publication date ``d + lag_days``
    business days onward, then forward-filled — never earlier. Returns a ``dates x series_id``
    frame. This is the data-plane no-lookahead guarantee for macro (mirrors
    ``shortdata.pit_align`` / ``fundamentals.as_of_panel``); the alpha layer only broadcasts it
    across tickers, it does not re-implement the lag.

    Robust to the two macro footguns a naive caller hits: a tz-naive ``series`` index against a
    tz-aware ``dates`` grid (FRED/ALFRED deliver naive dates) is normalized to the grid's tz
    before alignment (else the union index goes object-dtype and the panel silently returns all
    NaN); and weekend/holiday observations that ``BDay`` collapses onto the same next business
    day are de-duplicated (last wins) so the reindex cannot raise on duplicate labels.

    ``lags`` (optional) overrides ``lag_days`` **per column** — the publication-lag contract
    from :func:`quant.data.macro.catalog.pub_lags`. A monthly money-supply print dated the
    1st of the month is not knowable until ~4 weeks later; aligning it with the daily-rate
    default of one business day is a lookahead (macroflow spec §2.1).
    """
    dates = pd.DatetimeIndex(dates)
    if series.empty:
        return pd.DataFrame(index=dates)
    idx = pd.DatetimeIndex(series.index)
    if dates.tz is not None and idx.tz is None:
        idx = idx.tz_localize(dates.tz)
    elif dates.tz is None and idx.tz is not None:
        idx = idx.tz_localize(None)
    lag_map = dict(lags or {})
    aligned = series.copy()
    aligned.index = idx
    pieces = []
    for col in series.columns:
        lag = int(lag_map.get(str(col), lag_days))
        # Drop this column's own NaN rows *before* shifting: on a calendar-day frame a weekend
        # NaN shifted by BDay(lag) lands on the same business day as the preceding print and
        # the keep="last" dedup would let the NaN overwrite the real observation.
        obs = aligned[col].dropna()
        published = obs.copy()
        published.index = pd.DatetimeIndex(obs.index) + pd.tseries.offsets.BDay(lag)
        published = published[~published.index.duplicated(keep="last")].sort_index()
        pieces.append(
            published.reindex(published.index.union(dates)).sort_index().ffill().reindex(dates)
        )
    out = pd.concat(pieces, axis=1) if pieces else pd.DataFrame(index=dates)
    out.columns = list(series.columns)
    return out
