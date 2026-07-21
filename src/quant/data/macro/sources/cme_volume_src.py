"""CME exchange volume adapter — fixture CSV primary; live fetch optional.

CME Group's website often blocks automated scrapers (HTTP 403). Tests inject
fixtures via :func:`_get_text`; production may point ``url`` at a manually
mirrored CSV under the raw store. Non-200 / empty → empty frame, never raise.
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd
import requests
from loguru import logger

from quant.data.macro.base import MACRO_COLS, MacroSource, empty_series
from quant.data.macro.catalog import SERIES
from quant.data.macro.structure import parse_cme_volume_csv

# Default placeholder — operators mirror a ``date,product,volume`` CSV here.
_DEFAULT_URL = "https://www.cmegroup.com/market-data/volume-open-interest/equity-volume.csv"
_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
_OWNED = frozenset({"CME_ES_VOL"})


def _get_text(url: str, timeout: float = 20.0) -> str:
    try:
        resp = requests.get(url, headers={"User-Agent": _UA}, timeout=timeout)
    except requests.RequestException as exc:
        logger.warning("CME volume {} unreachable: {}", url, exc)
        return ""
    if resp.status_code != 200:
        logger.warning("CME volume {} HTTP {}", url, resp.status_code)
        return ""
    return resp.text


class CMEVolumeSource(MacroSource):
    name = "cme_volume"

    def __init__(self, url: str = _DEFAULT_URL, timeout: float = 20.0) -> None:
        self.url = url
        self.timeout = timeout

    def fetch(self, series_ids: list[str], start: datetime, end: datetime) -> pd.DataFrame:
        wanted = [s for s in series_ids if s in _OWNED and s in SERIES]
        if not wanted:
            return empty_series()
        text = _get_text(self.url, timeout=self.timeout)
        parsed = parse_cme_volume_csv(text, product="ES")
        if parsed.empty:
            return empty_series()
        lo, hi = _utc(start), _utc(end)
        parsed = parsed[(parsed["date"] >= lo) & (parsed["date"] <= hi)]
        out = parsed.assign(series_id="CME_ES_VOL", value=parsed["volume"])[MACRO_COLS]
        return out.sort_values("date").reset_index(drop=True)


def _utc(dt: datetime) -> pd.Timestamp:
    ts = pd.Timestamp(dt)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
