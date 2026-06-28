"""Yahoo macro source — free, keyless fallback via the v8 chart endpoint.

Hits ``query{1,2}.finance.yahoo.com/v8/finance/chart`` directly (same transport
trick as :class:`~quant.data.sources.yahoo_chart_src.YahooChartSource`), but maps
canonical macro ids to Yahoo's index tickers (``^TNX``, ``^VIX``, ``DX-Y.NYB``)
and normalizes the value: ``price`` series take dividend-adjusted close, others
take raw close, then everything is multiplied by the catalog ``yahoo_scale``
(the CBOE rate indices print yield x10). A series with no Yahoo symbol in the
catalog is skipped without a network call."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pandas as pd
import requests  # type: ignore[import-untyped]
from loguru import logger

from quant.data.macro.base import MACRO_COLS, MacroSource, empty_series
from quant.data.macro.catalog import SERIES

_HOSTS = ("query1.finance.yahoo.com", "query2.finance.yahoo.com")
_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"


class YahooMacroSource(MacroSource):
    name = "yahoo_macro"

    def __init__(self, timeout: float = 15.0) -> None:
        self.timeout = timeout

    def fetch(self, series_ids: list[str], start: datetime, end: datetime) -> pd.DataFrame:
        frames = [
            self._fetch_one(sid, start, end)
            for sid in series_ids
            if sid in SERIES and SERIES[sid].yahoo is not None
        ]
        frames = [f for f in frames if not f.empty]
        if not frames:
            return empty_series()
        return pd.concat(frames).sort_values(["series_id", "date"]).reset_index(drop=True)

    def _fetch_one(self, series_id: str, start: datetime, end: datetime) -> pd.DataFrame:
        meta = SERIES[series_id]
        params = {
            "period1": _epoch(start),
            "period2": _epoch(end),
            "interval": "1d",
            "events": "div,splits",
        }
        payload = self._get(str(meta.yahoo), params)
        result = (payload.get("chart") or {}).get("result")
        if not result:
            return empty_series()
        node = result[0]
        timestamps = node.get("timestamp") or []
        if not timestamps:
            return empty_series()
        indicators = node["indicators"]
        if meta.kind == "price":
            adj = (indicators.get("adjclose") or [{}])[0].get("adjclose")
            raw = adj if adj is not None else indicators["quote"][0].get("close")
        else:
            raw = indicators["quote"][0].get("close")

        out = pd.DataFrame(
            {
                "series_id": series_id,
                "date": pd.to_datetime(timestamps, unit="s", utc=True).normalize(),
                "value": pd.to_numeric(pd.Series(raw), errors="coerce") * meta.yahoo_scale,
            }
        )
        return out.dropna(subset=["value"])[MACRO_COLS]

    def _get(self, code: str, params: dict[str, object]) -> dict[str, Any]:
        last_err: Exception | None = None
        for host in _HOSTS:
            url = f"https://{host}/v8/finance/chart/{code}"
            try:
                resp = requests.get(
                    url, params=params, headers={"User-Agent": _UA}, timeout=self.timeout
                )
            except requests.RequestException as exc:
                last_err = exc
                continue
            if resp.status_code == 200:
                data: dict[str, Any] = resp.json()
                return data
            last_err = requests.HTTPError(f"{resp.status_code} for {url}")
        logger.warning("Yahoo macro {} unreachable: {}", code, last_err)
        return {"chart": {"result": None, "error": None}}


def _epoch(dt: datetime) -> int:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return int(dt.timestamp())
