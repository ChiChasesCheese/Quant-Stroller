"""CBOE options volume + put/call — free ``totalpc.csv`` into macro store.

**This mirror is frozen.** Measured 2026-08-30 (``research/data_recon/probe_sources.py``): the
CDN answers HTTP 200 with a well-formed 3253-row history whose last row is **2019-10-04**. The
route is alive; the *data* stopped almost seven years ago, and because a 200 with valid rows
looks exactly like health, nothing noticed. Reads past that date now raise
:class:`~quant.data.macro.base.StaleFeedError` instead of handing back a truncated series
(probe: ``tests/probes/test_cboe_frozen_feed.py``).

The live replacement exists on CBOE's side and is already half-built here: the per-day JSON at
``cdn.cboe.com/data/us/options/market_statistics/daily/<YYYY-MM-DD>_daily_options`` answers 200
with ``TOTAL PUT/CALL RATIO``, and :func:`quant.data.macro.structure.parse_cboe_daily_options`
parses it — but **no source calls it**. Wiring it is a backfill of ~1700 per-day requests, which
is a separate piece of work from refusing to serve the dead one."""

from __future__ import annotations

from datetime import datetime

import pandas as pd
import requests
from loguru import logger

from quant.data.macro.base import (
    MACRO_COLS,
    MacroSource,
    empty_series,
    require_fresh_feed,
)
from quant.data.macro.catalog import SERIES
from quant.data.macro.structure import parse_cboe_totalpc

_TOTALPC_URL = "https://cdn.cboe.com/resources/options/volume_and_call_put_ratios/totalpc.csv"
_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"

_OWNED = frozenset({"PCR_TOTAL", "CBOE_OPT_VOL"})

#: Grace for a genuinely live daily publisher (long weekend + a vendor posting lag). The
#: observed gap is 2522 days, so the exact value is not a close call — it only has to sit
#: far below 'years' and far above 'a holiday'.
_MAX_STALE_DAYS = 10

CBOE_TOTALPC_REMEDY = (
    "The totalpc.csv mirror has been frozen since 2019-10-04; the live route is the per-day "
    "market_statistics JSON (parse_cboe_daily_options), which no source is wired to yet."
)


def _get_text(url: str, timeout: float = 20.0) -> str:
    try:
        resp = requests.get(url, headers={"User-Agent": _UA}, timeout=timeout)
    except requests.RequestException as exc:
        logger.warning("CBOE volume {} unreachable: {}", url, exc)
        return ""
    if resp.status_code != 200:
        logger.warning("CBOE volume {} HTTP {}", url, resp.status_code)
        return ""
    return resp.text


class CBOEVolumeSource(MacroSource):
    """Serves ``PCR_TOTAL`` and ``CBOE_OPT_VOL`` from CBOE totalpc history."""

    name = "cboe_volume"

    def __init__(self, timeout: float = 20.0) -> None:
        self.timeout = timeout

    def fetch(self, series_ids: list[str], start: datetime, end: datetime) -> pd.DataFrame:
        wanted = [s for s in series_ids if s in _OWNED and s in SERIES]
        if not wanted:
            return empty_series()
        text = _get_text(_TOTALPC_URL, timeout=self.timeout)
        if not text:
            return empty_series()
        parsed = parse_cboe_totalpc(text)
        if not parsed.empty:
            require_fresh_feed(
                source="cboe_volume (totalpc.csv)",
                last=parsed["date"].max(),
                requested_end=end,
                max_stale_days=_MAX_STALE_DAYS,
                remedy=CBOE_TOTALPC_REMEDY,
            )
        lo, hi = _utc(start), _utc(end)
        parsed = parsed[(parsed["date"] >= lo) & (parsed["date"] <= hi)]
        frames: list[pd.DataFrame] = []
        if "PCR_TOTAL" in wanted:
            frames.append(
                parsed.assign(series_id="PCR_TOTAL", value=parsed["pc_ratio"])[MACRO_COLS]
            )
        if "CBOE_OPT_VOL" in wanted:
            frames.append(
                parsed.assign(series_id="CBOE_OPT_VOL", value=parsed["total"])[MACRO_COLS]
            )
        if not frames:
            return empty_series()
        return pd.concat(frames).sort_values(["series_id", "date"]).reset_index(drop=True)


def _utc(dt: datetime) -> pd.Timestamp:
    ts = pd.Timestamp(dt)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
