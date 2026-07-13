"""ALFRED vintage macro source — the series *as it was published* on a given date.

FRED silently rewrites history: revised macro aggregates (UNRATE, GDP, payrolls)
carry years of benchmark/seasonal revisions, so the "latest" series is NOT what
a strategy could have known. ALFRED (ArchivaL FRED) snapshots every vintage;
this source reads the keyless CSV endpoint

    https://alfred.stlouisfed.org/graph/alfredgraph.csv?id=<fred_id>&vintage_date=<YYYY-MM-DD>

and returns the standard long-format macro records, so ``load_macro(...,
vintage=...)`` gives true point-in-time values through the normal store/cache.

The canonical-id -> FRED-id map is the catalog's ``fred=`` field; ids without
one are skipped without a network call (composite-source convention). Market
series (yields, VIX) are effectively unrevised — vintages matter for the
*statistical* aggregates. Systematic vintage *enumeration* (every release date)
needs the free FRED API key (``api.stlouisfed.org/fred/release/dates``); this
keyless path covers sampling named vintage dates, which is what the lookahead
audit requires. Upgrade path: add ``FRED_API_KEY`` to ``.env`` and extend this
source with a ``vintage_dates()`` helper."""

from __future__ import annotations

from datetime import datetime
from io import StringIO

import pandas as pd
import requests
from loguru import logger

from quant.data.macro.base import MACRO_COLS, MacroSource, empty_series
from quant.data.macro.catalog import SERIES

_URL = "https://alfred.stlouisfed.org/graph/alfredgraph.csv"


class AlfredVintageSource(MacroSource):
    """Serve macro series as published on ``vintage`` (ISO date, e.g. ``2008-09-05``)."""

    name = "alfred"

    def __init__(self, vintage: str, timeout: float = 30.0) -> None:
        self.vintage = str(pd.Timestamp(vintage).date())
        self.timeout = timeout

    def fetch(self, series_ids: list[str], start: datetime, end: datetime) -> pd.DataFrame:
        frames = [
            self._fetch_one(sid, start, end)
            for sid in series_ids
            if sid in SERIES and SERIES[sid].fred is not None
        ]
        frames = [f for f in frames if not f.empty]
        if not frames:
            return empty_series()
        return pd.concat(frames).sort_values(["series_id", "date"]).reset_index(drop=True)

    def _fetch_one(self, series_id: str, start: datetime, end: datetime) -> pd.DataFrame:
        fred_id = SERIES[series_id].fred
        text = self._get({"id": str(fred_id), "vintage_date": self.vintage})
        if not text:
            return empty_series()
        raw = pd.read_csv(StringIO(text))
        if raw.shape[1] < 2:
            return empty_series()
        out = pd.DataFrame(
            {
                "series_id": series_id,
                "date": pd.to_datetime(raw.iloc[:, 0], utc=True, errors="coerce"),
                # ALFRED prints "." for missing observations
                "value": pd.to_numeric(raw.iloc[:, 1], errors="coerce"),
            }
        ).dropna(subset=["date", "value"])
        out = out[(out["date"] >= _utc(start)) & (out["date"] <= _utc(end))]
        return out.reset_index(drop=True)[MACRO_COLS]

    def _get(self, params: dict[str, str]) -> str:
        try:
            resp = requests.get(_URL, params=params, timeout=self.timeout)
        except requests.RequestException as exc:
            logger.warning("ALFRED {} unreachable: {}", params, exc)
            return ""
        if resp.status_code != 200:
            logger.warning("ALFRED {} HTTP {}", params, resp.status_code)
            return ""
        return resp.text


def _utc(dt: datetime) -> pd.Timestamp:
    ts = pd.Timestamp(dt)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
