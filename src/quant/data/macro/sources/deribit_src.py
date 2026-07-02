"""Deribit macro source - free, keyless crypto implied-vol indices (DVOL).

DVOL is Deribit's 30-day forward implied-volatility index for BTC / ETH - the
crypto analogue of VIX, in annualized percent. Pulled from the public
``/api/v2/public/get_volatility_index_data`` endpoint (no key), daily resolution.
BTC DVOL history starts 2021-03.

Only canonical ids with a ``deribit`` currency in the catalog are served; anything
else is skipped without a network call (a composite falls through to the next
vendor). Deribit returns candles as ``[ts_ms, open, high, low, close]``; we take
the daily close. Network failure degrades to empty (logged), never raises.

This is the *index*; the full option chain (per-strike IV, greeks) is a separate,
larger adapter - see research/BACKLOG.md."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd
import requests
from loguru import logger

from quant.data.macro.base import MACRO_COLS, MacroSource, empty_series
from quant.data.macro.catalog import SERIES

_URL = "https://www.deribit.com/api/v2/public/get_volatility_index_data"
_DAY_MS = 86_400_000
_CHUNK_DAYS = 900  # endpoint caps at 1000 daily candles/request; chunk under that


class DeribitVolSource(MacroSource):
    name = "deribit_dvol"

    def __init__(self, timeout: float = 20.0) -> None:
        self.timeout = timeout

    def fetch(self, series_ids: list[str], start: datetime, end: datetime) -> pd.DataFrame:
        frames = [
            self._fetch_one(sid, start, end)
            for sid in series_ids
            if sid in SERIES and SERIES[sid].deribit is not None
        ]
        frames = [f for f in frames if not f.empty]
        if not frames:
            return empty_series()
        return pd.concat(frames).sort_values(["series_id", "date"]).reset_index(drop=True)

    def _fetch_one(self, series_id: str, start: datetime, end: datetime) -> pd.DataFrame:
        currency = str(SERIES[series_id].deribit)
        # The endpoint returns at most 1000 daily candles per call, so walk the
        # window in <1000-day chunks and concatenate to get the full history.
        lo = _epoch_ms(start)
        hi = _epoch_ms(end)
        step = _CHUNK_DAYS * _DAY_MS
        rows: list[list[float]] = []
        cursor = lo
        while cursor < hi:
            chunk_hi = min(cursor + step, hi)
            rows.extend(self._get(self._params(currency, cursor, chunk_hi)))
            cursor = chunk_hi
        if not rows:
            return empty_series()
        arr = pd.DataFrame(rows, columns=["ts_ms", "open", "high", "low", "close"])
        out = pd.DataFrame(
            {
                "series_id": series_id,
                "date": pd.to_datetime(arr["ts_ms"], unit="ms", utc=True).dt.normalize(),
                "value": pd.to_numeric(arr["close"], errors="coerce"),
            }
        )
        return (
            out.dropna(subset=["value"])
            .drop_duplicates(subset=["date"], keep="last")
            .sort_values("date")
            .reset_index(drop=True)[MACRO_COLS]
        )

    @staticmethod
    def _params(currency: str, start_ms: int, end_ms: int) -> dict[str, str | int]:
        return {
            "currency": currency,
            "start_timestamp": start_ms,
            "end_timestamp": end_ms,
            "resolution": "1D",
        }

    def _get(self, params: dict[str, str | int]) -> list[list[float]]:
        try:
            resp = requests.get(_URL, params=params, timeout=self.timeout)
        except requests.RequestException as exc:
            logger.warning("Deribit DVOL unreachable: {}", exc)
            return []
        if resp.status_code != 200:
            logger.warning("Deribit DVOL HTTP {}", resp.status_code)
            return []
        payload: dict[str, Any] = resp.json()
        data = (payload.get("result") or {}).get("data")
        return data if isinstance(data, list) else []


def _epoch_ms(dt: datetime) -> int:
    ts = pd.Timestamp(dt)
    ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
    return int(ts.timestamp() * 1000)
