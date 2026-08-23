"""Eastmoney data-center — full-history China money supply (M0/M1/M2), keyless.

The NBS mirror on DBnomics only serves a rolling 13-month window and the OECD mirrors on
FRED stopped in 2019/2023, so the long history of Chinese money aggregates comes from the
same public endpoint ``akshare.macro_china_money_supply`` wraps::

    https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_ECONOMY_CURRENCY_SUPPLY

Rows are monthly from 2008-01 with ``BASIC_CURRENCY`` (M2), ``CURRENCY`` (M1) and
``FREE_CASH`` (M0), all in CNY 100 million — the NBS unit, so the two vendors are
interchangeable in the store. Catalog tag ``eastmoney="currency_supply:<COLUMN>"``.
Observations are stamped on the first day of the reference month, visibility pushed
forward by the catalog publication lag.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd
import requests
from loguru import logger

from quant.data.macro.base import MACRO_COLS, MacroSource, empty_series
from quant.data.macro.catalog import SERIES

_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
_UA = {"User-Agent": "Mozilla/5.0 (quant-research)"}


def parse_currency_supply(rows: list[dict[str, Any]], series_id: str, column: str) -> pd.DataFrame:
    recs: list[dict[str, object]] = []
    for row in rows:
        val = row.get(column)
        date = row.get("REPORT_DATE")
        if val is None or not date:
            continue
        try:
            recs.append({"date": str(date)[:10], "value": float(val)})
        except (TypeError, ValueError):
            continue
    if not recs:
        return empty_series()
    out = pd.DataFrame(recs)
    out["date"] = pd.to_datetime(out["date"], utc=True)
    out = out.drop_duplicates(subset=["date"], keep="last")
    out["series_id"] = series_id
    return out.loc[:, MACRO_COLS].sort_values("date").reset_index(drop=True)


class EastmoneyMacroSource(MacroSource):
    name = "eastmoney"

    def __init__(self, timeout: float = 30.0) -> None:
        self.timeout = timeout

    def fetch(self, series_ids: list[str], start: datetime, end: datetime) -> pd.DataFrame:
        wanted = [
            (s, SERIES[s].eastmoney) for s in series_ids if s in SERIES and SERIES[s].eastmoney
        ]
        if not wanted:
            return empty_series()
        reports: dict[str, list[dict[str, Any]]] = {}
        frames = []
        for sid, tag in wanted:
            report, column = str(tag).split(":")
            if report not in reports:
                reports[report] = self._get(report)
            frame = parse_currency_supply(reports[report], sid, column)
            if not frame.empty:
                frames.append(frame)
        if not frames:
            return empty_series()
        out = pd.concat(frames, ignore_index=True)
        lo, hi = _utc(start), _utc(end)
        out = out[(out["date"] >= lo) & (out["date"] <= hi)]
        return out.sort_values(["series_id", "date"]).reset_index(drop=True)

    def _get(self, report: str) -> list[dict[str, Any]]:
        name = {"currency_supply": "RPT_ECONOMY_CURRENCY_SUPPLY"}.get(report)
        if name is None:
            return []
        rows: list[dict[str, Any]] = []
        page = 1
        while True:
            params: dict[str, str | int] = {
                "reportName": name,
                "columns": "ALL",
                "pageSize": 500,
                "pageNumber": page,
                "sortColumns": "REPORT_DATE",
                "sortTypes": 1,
            }
            try:
                resp = requests.get(_URL, params=params, headers=_UA, timeout=self.timeout)
                resp.raise_for_status()
                payload = resp.json()
            except (requests.RequestException, ValueError) as exc:
                logger.warning("Eastmoney {} unreachable: {}", name, exc)
                return rows
            result = payload.get("result") or {}
            data = result.get("data") or []
            rows.extend(data)
            if page >= int(result.get("pages") or 1) or not data:
                return rows
            page += 1


def _utc(dt: datetime) -> pd.Timestamp:
    ts = pd.Timestamp(dt)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
