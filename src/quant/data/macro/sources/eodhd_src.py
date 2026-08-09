"""EODHD macro source — reads priced macro series off the EOD endpoint.

Government-bond yields (``US10Y.GBOND``), index levels (``VIX.INDX``,
``DXY.INDX``) and credit ETFs (``HYG.US``) all come back from the same
``/api/eod`` route as a JSON list of ``{date, close, adjusted_close, ...}``.
A rate/index series takes ``close`` (the yield / level); a ``price`` series
takes ``adjusted_close`` (dividend-adjusted total return — the meaningful
"value" for a credit ETF ratio).

The API key is read from :func:`quant.config.settings` unless injected. A series
the plan is not entitled to answers HTTP 403 ``Forbidden``; that series is
skipped (empty), never raised, so :class:`CompositeMacroSource` can fall back to
Yahoo. An empty key short-circuits with no network call at all."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd
import requests
from loguru import logger

from quant.config import redact_secrets, settings
from quant.data.macro.base import MACRO_COLS, MacroSource, empty_series
from quant.data.macro.catalog import SERIES

_BASE = "https://eodhd.com/api/eod"


class EODHDMacroSource(MacroSource):
    name = "eodhd"

    def __init__(self, api_key: str | None = None, timeout: float = 20.0) -> None:
        self.api_key = api_key if api_key is not None else settings().eodhd_api_key
        self.timeout = timeout

    def fetch(self, series_ids: list[str], start: datetime, end: datetime) -> pd.DataFrame:
        if not self.api_key:
            logger.debug("EODHDMacroSource: no api key, skipping {}", series_ids)
            return empty_series()
        frames = [
            self._fetch_one(sid, start, end)
            for sid in series_ids
            if sid in SERIES and SERIES[sid].eodhd is not None
        ]
        frames = [f for f in frames if not f.empty]
        if not frames:
            return empty_series()
        return pd.concat(frames).sort_values(["series_id", "date"]).reset_index(drop=True)

    def _fetch_one(self, series_id: str, start: datetime, end: datetime) -> pd.DataFrame:
        meta = SERIES[series_id]
        params = {
            "api_token": self.api_key,
            "fmt": "json",
            "from": start.date().isoformat(),
            "to": end.date().isoformat(),
            "period": "d",
        }
        try:
            resp = requests.get(f"{_BASE}/{meta.eodhd}", params=params, timeout=self.timeout)
        except requests.RequestException as exc:
            # The exception message carries the request URL, and the URL carries
            # ``api_token=<key>`` — a transport failure would otherwise write a LIVE key
            # into the log sink (qs-wm55).
            logger.warning("EODHD {} unreachable: {}", series_id, redact_secrets(str(exc)))
            return empty_series()
        if resp.status_code != 200:
            logger.warning("EODHD {} -> HTTP {} (skipped)", series_id, resp.status_code)
            return empty_series()
        try:
            rows: list[dict[str, Any]] = resp.json()
        except ValueError:
            return empty_series()
        if not rows:
            return empty_series()

        field = "adjusted_close" if meta.kind == "price" else "close"
        df = pd.DataFrame(rows)
        value = df[field].where(df[field].notna(), df.get("close"))
        out = pd.DataFrame(
            {
                "series_id": series_id,
                "date": pd.to_datetime(df["date"], utc=True),
                "value": pd.to_numeric(value, errors="coerce"),
            }
        )
        return out.dropna(subset=["value"])[MACRO_COLS]
