"""OKX crypto structure ratio — monthly perp quote vol / spot quote vol."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd
import requests
from loguru import logger

from quant.data.macro.base import MACRO_COLS, MacroSource, empty_series
from quant.data.macro.catalog import SERIES
from quant.data.macro.structure import parse_okx_candles, structure_ratio

_SPOT = "BTC-USDT"
_SWAP = "BTC-USDT-SWAP"
_BASE = "https://www.okx.com/api/v5/market/candles"
_OWNED = frozenset({"CRYPTO_PERP_SPOT_VOL_RATIO"})


class OKXStructureSource(MacroSource):
    """``CRYPTO_PERP_SPOT_VOL_RATIO`` from OKX monthly candles (keyless)."""

    name = "okx_structure"

    def __init__(self, timeout: float = 20.0) -> None:
        self.timeout = timeout

    def fetch(self, series_ids: list[str], start: datetime, end: datetime) -> pd.DataFrame:
        if (
            "CRYPTO_PERP_SPOT_VOL_RATIO" not in series_ids
            or "CRYPTO_PERP_SPOT_VOL_RATIO" not in SERIES
        ):
            return empty_series()
        spot = parse_okx_candles(self._candles(_SPOT))
        swap = parse_okx_candles(self._candles(_SWAP))
        if spot.empty or swap.empty:
            return empty_series()
        # Monthly bars already — map open to month-end for a stable macro date.
        spot_m = _to_month_end(spot.set_index("date")["quote_volume"])
        swap_m = _to_month_end(swap.set_index("date")["quote_volume"])
        ratio = structure_ratio(swap_m, spot_m)
        lo, hi = _utc(start), _utc(end)
        ratio = ratio[(ratio.index >= lo) & (ratio.index <= hi)]
        if ratio.empty:
            return empty_series()
        out = pd.DataFrame(
            {
                "series_id": "CRYPTO_PERP_SPOT_VOL_RATIO",
                "date": ratio.index,
                "value": ratio.to_numpy(),
            }
        )
        return out.reset_index(drop=True)[MACRO_COLS]

    def _candles(self, inst_id: str) -> dict[str, Any]:
        url = f"{_BASE}?instId={inst_id}&bar=1M&limit=100"
        try:
            resp = requests.get(url, timeout=self.timeout)
        except requests.RequestException as exc:
            logger.warning("OKX candles {} unreachable: {}", inst_id, exc)
            return {"data": []}
        if resp.status_code != 200:
            logger.warning("OKX candles {} HTTP {}", inst_id, resp.status_code)
            return {"data": []}
        data: dict[str, Any] = resp.json()
        return data


def _to_month_end(series: pd.Series) -> pd.Series:
    idx = pd.DatetimeIndex(series.index)
    idx = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    # Month-start open → month-end label.
    month_ends = (idx + pd.offsets.MonthEnd(0)).normalize()
    out = pd.Series(series.to_numpy(), index=month_ends)
    return out[~out.index.duplicated(keep="last")].sort_index()


def _utc(dt: datetime) -> pd.Timestamp:
    ts = pd.Timestamp(dt)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
