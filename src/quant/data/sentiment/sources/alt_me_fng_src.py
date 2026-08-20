"""Alternative.me crypto Fear & Greed source - free, keyless, daily.

Hits ``https://api.alternative.me/fng/`` which returns the *entire* daily history
(``limit=0``) as ``{value, value_classification, timestamp}`` records - value is a
0-100 string on the Fear & Greed convention (0 = extreme fear, 100 = extreme
greed), timestamp is a unix-second string at UTC midnight. There is no
server-side date filter, so we pull all and clip to ``[start, end]``.

Only the canonical id ``CRYPTO_FNG`` is served; any other id is skipped without a
network call, matching the ``MacroSource`` contract (a composite/fallback fills
the gap). Network failure degrades to empty (logged), never raises.

A sentiment record is keyed by ``(series_id, date)`` and carries a single
``value``. ``series_id`` is the *canonical* id from
:mod:`quant.data.sentiment.catalog` (``CRYPTO_FNG``, ...), not a vendor symbol -
adapters translate. This mirrors :mod:`quant.data.macro.base` on purpose so the
store / ingest / cache-first machinery is identical across the two families."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd
import requests
from loguru import logger

SENTIMENT_COLS = ["series_id", "date", "value"]


def empty_series() -> pd.DataFrame:
    return pd.DataFrame(columns=SENTIMENT_COLS)


class SentimentAccessError(RuntimeError):
    """A sentiment endpoint exists but the current data plan/allowlist can't reach it.

    Raised by paved-but-dormant sources (AAII survey, CNN feed, put/call) so that
    entitling them later is a one-line change, not a new integration - the same
    pattern as :class:`quant.data.macro.base.MacroAccessError`."""


_URL = "https://api.alternative.me/fng/"
_SERVED = "CRYPTO_FNG"


def _utc(dt: datetime) -> pd.Timestamp:
    ts = pd.Timestamp(dt)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


class AlternativeMeCryptoFngSource:
    name = "alternative_me_fng"

    def __init__(self, timeout: float = 20.0) -> None:
        self.timeout = timeout

    def fetch(self, series_ids: list[str], start: datetime, end: datetime) -> pd.DataFrame:
        if _SERVED not in series_ids:
            return empty_series()
        records = self._get_all()
        if not records:
            return empty_series()
        df = pd.DataFrame(
            {
                "series_id": _SERVED,
                "date": pd.to_datetime([int(r["timestamp"]) for r in records], unit="s", utc=True),
                "value": pd.to_numeric([r["value"] for r in records], errors="coerce"),
            }
        )
        df = df[(df["date"] >= _utc(start)) & (df["date"] <= _utc(end))]
        return (
            df.dropna(subset=["value"]).sort_values("date").reset_index(drop=True)[SENTIMENT_COLS]
        )

    def _get_all(self) -> list[dict[str, Any]]:
        params: dict[str, str | int] = {"limit": 0, "format": "json"}
        try:
            resp = requests.get(_URL, params=params, timeout=self.timeout)
        except requests.RequestException as exc:
            logger.warning("Alternative.me FNG unreachable: {}", exc)
            return []
        if resp.status_code != 200:
            logger.warning("Alternative.me FNG HTTP {}", resp.status_code)
            return []
        payload: dict[str, Any] = resp.json()
        data = payload.get("data")
        return data if isinstance(data, list) else []
