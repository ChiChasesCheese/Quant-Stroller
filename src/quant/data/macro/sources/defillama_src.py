"""DefiLlama stablecoin aggregate — on-chain dollar liquidity as a macro series.

``https://stablecoins.llama.fi/stablecoincharts/all`` returns the daily total circulating
supply of every tracked stablecoin (USD-pegged bucket used here), from 2017-11. Keyless.

Caveat recorded in ``research/data_sources_survey.md``: DefiLlama *recomputes* history when
it adds or re-classifies a coin, so this is a latest-revised series like FRED's default —
fine for a liquidity *level* whose day-to-day changes are what the features consume, not
fine for anything where the revision itself is the signal. Daily points are stamped on the
UTC day and become visible next business day (``pub_lag_bdays=1``).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd
import requests
from loguru import logger

from quant.data.macro.base import MACRO_COLS, MacroSource, empty_series
from quant.data.macro.catalog import SERIES

_URL = "https://stablecoins.llama.fi/stablecoincharts/all"


def parse_stablecoin_chart(rows: list[dict[str, Any]], series_id: str) -> pd.DataFrame:
    """``[{"date": "1511913600", "totalCirculatingUSD": {"peggedUSD": ...}}, ...]`` → records."""
    recs: list[dict[str, object]] = []
    for row in rows:
        bucket = row.get("totalCirculatingUSD") or row.get("totalCirculating") or {}
        val = bucket.get("peggedUSD") if isinstance(bucket, dict) else None
        if val is None:
            continue
        try:
            recs.append({"date": int(row["date"]), "value": float(val)})
        except (KeyError, TypeError, ValueError):
            continue
    if not recs:
        return empty_series()
    out = pd.DataFrame(recs)
    out["date"] = pd.to_datetime(out["date"], unit="s", utc=True).dt.normalize()
    out = out.drop_duplicates(subset=["date"], keep="last")
    out["series_id"] = series_id
    return out.loc[:, MACRO_COLS].sort_values("date").reset_index(drop=True)


class DefiLlamaStablecoinSource(MacroSource):
    name = "defillama"

    def __init__(self, timeout: float = 30.0) -> None:
        self.timeout = timeout

    def fetch(self, series_ids: list[str], start: datetime, end: datetime) -> pd.DataFrame:
        wanted = [s for s in series_ids if s in SERIES and SERIES[s].defillama]
        if not wanted:
            return empty_series()
        rows = self._get()
        frames = [parse_stablecoin_chart(rows, sid) for sid in wanted]
        frames = [f for f in frames if not f.empty]
        if not frames:
            return empty_series()
        out = pd.concat(frames, ignore_index=True)
        lo, hi = _utc(start), _utc(end)
        out = out[(out["date"] >= lo) & (out["date"] <= hi)]
        return out.sort_values(["series_id", "date"]).reset_index(drop=True)

    def _get(self) -> list[dict[str, Any]]:
        try:
            resp = requests.get(_URL, timeout=self.timeout)
            resp.raise_for_status()
            data: list[dict[str, Any]] = resp.json()
            return data
        except (requests.RequestException, ValueError) as exc:
            logger.warning("DefiLlama stablecoins unreachable: {}", exc)
            return []


def _utc(dt: datetime) -> pd.Timestamp:
    ts = pd.Timestamp(dt)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
