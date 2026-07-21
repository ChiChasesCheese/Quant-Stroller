"""CBOE options volume + put/call — free ``totalpc.csv`` into macro store."""

from __future__ import annotations

from datetime import datetime

import pandas as pd
import requests
from loguru import logger

from quant.data.macro.base import MACRO_COLS, MacroSource, empty_series
from quant.data.macro.catalog import SERIES
from quant.data.macro.structure import parse_cboe_totalpc

_TOTALPC_URL = "https://cdn.cboe.com/resources/options/volume_and_call_put_ratios/totalpc.csv"
_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"

_OWNED = frozenset({"PCR_TOTAL", "CBOE_OPT_VOL"})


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
