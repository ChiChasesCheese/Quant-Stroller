"""OKX contract open-interest / volume stats — exchange-side crypto leverage as macro series.

``GET /api/v5/rubik/stat/contracts/open-interest-volume?ccy=BTC&period=1D`` returns
``[[ts_ms, oi_usd, vol_usd], ...]`` (newest first), keyless, reachable from every region
the repo runs in (Binance fapi is 451 here, OKX is the project's default crypto venue).
History depth is what the endpoint serves (~1-2 years); the store accretes forward.

Catalog tag ``okx_stat="CCY:oi" | "CCY:vol"`` selects the column. Daily points are
stamped on the UTC day, visible next business day.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd
import requests
from loguru import logger

from quant.data.macro.base import MACRO_COLS, MacroSource, empty_series
from quant.data.macro.catalog import SERIES

_URL = "https://www.okx.com/api/v5/rubik/stat/contracts/open-interest-volume"
_COL = {"oi": 1, "vol": 2}


def parse_okx_oi_volume(rows: list[list[Any]], series_id: str, field: str) -> pd.DataFrame:
    idx = _COL[field]
    recs: list[dict[str, object]] = []
    for row in rows:
        try:
            recs.append({"date": int(row[0]), "value": float(row[idx])})
        except (IndexError, TypeError, ValueError):
            continue
    if not recs:
        return empty_series()
    out = pd.DataFrame(recs)
    out["date"] = pd.to_datetime(out["date"], unit="ms", utc=True).dt.normalize()
    out = out.drop_duplicates(subset=["date"], keep="last")
    out["series_id"] = series_id
    return out.loc[:, MACRO_COLS].sort_values("date").reset_index(drop=True)


class OKXContractStatSource(MacroSource):
    name = "okx_stat"

    def __init__(self, timeout: float = 20.0) -> None:
        self.timeout = timeout

    def fetch(self, series_ids: list[str], start: datetime, end: datetime) -> pd.DataFrame:
        frames = []
        cache: dict[str, list[list[Any]]] = {}
        for sid in series_ids:
            spec = SERIES.get(sid)
            if spec is None or not spec.okx_stat:
                continue
            ccy, field = spec.okx_stat.split(":")
            if ccy not in cache:
                cache[ccy] = self._get(ccy)
            frame = parse_okx_oi_volume(cache[ccy], sid, field)
            if not frame.empty:
                frames.append(frame)
        if not frames:
            return empty_series()
        out = pd.concat(frames, ignore_index=True)
        lo, hi = _utc(start), _utc(end)
        out = out[(out["date"] >= lo) & (out["date"] <= hi)]
        return out.sort_values(["series_id", "date"]).reset_index(drop=True)

    def _get(self, ccy: str) -> list[list[Any]]:
        try:
            resp = requests.get(_URL, params={"ccy": ccy, "period": "1D"}, timeout=self.timeout)
            resp.raise_for_status()
            payload = resp.json()
            if str(payload.get("code")) != "0":
                logger.warning("OKX stat {}: {}", ccy, payload.get("msg"))
                return []
            data: list[list[Any]] = payload.get("data") or []
            return data
        except (requests.RequestException, ValueError) as exc:
            logger.warning("OKX contract stat {} unreachable: {}", ccy, exc)
            return []


def _utc(dt: datetime) -> pd.Timestamp:
    ts = pd.Timestamp(dt)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
