"""CBOE macro source - free vol indices off the CBOE CDN.

Serves the volatility term structure (``VIX9D`` / ``VIX3M`` / ``VIX6M``) and
vol-of-vol (``VVIX``) that Yahoo/EODHD don't cleanly expose, by reading CBOE's
public daily-history CSVs
(``cdn.cboe.com/api/global/us_indices/daily_prices/<STEM>_History.csv``). Deep
history and authoritative (VVIX from 2006, VIX3M from 2009).

Only canonical ids with a ``cboe`` file stem in the catalog are served; anything
else is skipped without a network call, so a composite falls through to the next
vendor. CSVs come in two shapes - ``DATE,OPEN,HIGH,LOW,CLOSE`` (take CLOSE) and
``DATE,VVIX`` (take the second column); both are handled. Network failure
degrades to empty (logged), never raises."""

from __future__ import annotations

from datetime import datetime
from io import StringIO

import pandas as pd
import requests
from loguru import logger

from quant.data.macro.base import MACRO_COLS, MacroSource, empty_series
from quant.data.macro.catalog import SERIES

_BASE = "https://cdn.cboe.com/api/global/us_indices/daily_prices/{stem}_History.csv"
_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"


class CBOEIndexSource(MacroSource):
    name = "cboe"

    def __init__(self, timeout: float = 20.0) -> None:
        self.timeout = timeout

    def fetch(self, series_ids: list[str], start: datetime, end: datetime) -> pd.DataFrame:
        frames = [
            self._fetch_one(sid, start, end)
            for sid in series_ids
            if sid in SERIES and SERIES[sid].cboe is not None
        ]
        frames = [f for f in frames if not f.empty]
        if not frames:
            return empty_series()
        return pd.concat(frames).sort_values(["series_id", "date"]).reset_index(drop=True)

    def _fetch_one(self, series_id: str, start: datetime, end: datetime) -> pd.DataFrame:
        stem = SERIES[series_id].cboe
        text = self._get(_BASE.format(stem=stem))
        if not text:
            return empty_series()
        raw = pd.read_csv(StringIO(text))
        date_col = raw.columns[0]  # "DATE"
        value_col = "CLOSE" if "CLOSE" in raw.columns else raw.columns[-1]
        out = pd.DataFrame(
            {
                "series_id": series_id,
                "date": pd.to_datetime(raw[date_col], utc=True, errors="coerce").dt.normalize(),
                "value": pd.to_numeric(raw[value_col], errors="coerce"),
            }
        ).dropna(subset=["date", "value"])
        out = out[(out["date"] >= _utc(start)) & (out["date"] <= _utc(end))]
        return out.reset_index(drop=True)[MACRO_COLS]

    def _get(self, url: str) -> str:
        try:
            resp = requests.get(url, headers={"User-Agent": _UA}, timeout=self.timeout)
        except requests.RequestException as exc:
            logger.warning("CBOE {} unreachable: {}", url, exc)
            return ""
        if resp.status_code != 200:
            logger.warning("CBOE {} HTTP {}", url, resp.status_code)
            return ""
        return resp.text


def _utc(dt: datetime) -> pd.Timestamp:
    ts = pd.Timestamp(dt)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
