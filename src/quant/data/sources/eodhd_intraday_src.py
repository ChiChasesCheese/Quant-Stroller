"""EODHD intraday source — 1m/5m/1h bars off the ``/api/intraday`` endpoint.

Same ``DataSource`` contract as the daily sources (``fetch_bars -> [ts, open,
high, low, close, volume]`` tz-aware UTC), but talks to EODHD's intraday route,
which takes a unix ``from``/``to`` window and an ``interval``. The endpoint caps
the span per request, so a long range is split into chunks and concatenated +
deduped on ``ts``. Depth is finite (1m ~120 days, 5m ~600, 1h years): a window
older than the vendor keeps simply returns empty for that chunk (logged, not an
error) — deeper history comes from forward-accumulation or a coarser timeframe.

Symbol → EODHD code: ``us.stock.AAPL -> AAPL.US``, ``crypto.spot.BTC/USDT ->
BTC-USD.CC`` (EODHD prices crypto in USD), ``fx.spot.EURUSD -> EURUSD.FOREX``.
Key from ``settings().eodhd_api_key``; an empty key short-circuits with no call.

**qs-3jxz bar-timestamp verdict: OPEN-stamped, confirmed empirically, now shifted to close.**
``research/probes/qs-3jxz_eodhd_intraday_probe.py`` / ``.json`` / ``.txt`` pulled AAPL 1m bars
for an ordinary trading day and looked at the bars around the 09:30 ET regular-session open
(13:30 UTC on a DST day): the bar timestamped ``13:30:00`` carried the ~1.29M-share opening-
auction volume spike (vs ~10-90k on the adjacent pre-market minutes and ~200-300k on the
following minutes) — the auction print falls INSIDE the bar labeled ``13:30:00``, which is only
possible if the vendor labels a bar by its START. A close-time label would have put that print
in the bar timestamped ``13:29:00`` instead. This is priority-#1 in qs-3jxz (this source feeds
the CLI's ``quant ingest -t 1m`` intraday route — not the daily ``.baseline_cache``, which is
``EODHDEODSource`` only, see that module's docstring; the forward-accumulation cron path,
``quant.data.intraday_accumulate``, was retired as a zero-consumer surface in qs-6yyk.6). Fixed
here: ``fetch_bars`` shifts every returned ``ts`` by one bar width (open + width = close)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pandas as pd
import requests
from loguru import logger

from quant.config import redact_secrets, settings
from quant.core.clock import require_tz_aware
from quant.core.symbols import Symbol
from quant.data.base import DataSource, empty_bars

_BASE = "https://eodhd.com/api/intraday"
_TF_MAP = {"1m": "1m", "5m": "5m", "1h": "1h"}
# max days per request, per timeframe — keeps each response within the endpoint cap
_CHUNK_DAYS = {"1m": 7, "5m": 30, "1h": 120}
# qs-3jxz: bar width per timeframe, added to the vendor's OPEN-stamped ts to land on close.
_TF_WIDTH = {
    "1m": pd.Timedelta(minutes=1),
    "5m": pd.Timedelta(minutes=5),
    "1h": pd.Timedelta(hours=1),
}
_COLS = ["ts", "open", "high", "low", "close", "volume"]


def eodhd_code(symbol: Symbol) -> str:
    """Translate a Symbol to the EODHD intraday ticker for its market."""
    if symbol.market_full == "us.stock":
        return f"{symbol.code}.US"
    if symbol.market_full == "crypto.spot":
        base = symbol.code.split("/")[0]
        return f"{base}-USD.CC"
    if symbol.market_full == "fx.spot":
        return f"{symbol.code.replace('/', '')}.FOREX"
    raise ValueError(f"no EODHD intraday code mapping for {symbol.market_full}")


class EODHDIntradaySource(DataSource):
    name = "eodhd_intraday"
    supported_markets = ("us.stock", "crypto.spot", "fx.spot")

    def __init__(self, api_key: str | None = None, timeout: float = 30.0) -> None:
        self.api_key = api_key if api_key is not None else settings().eodhd_api_key
        self.timeout = timeout

    def fetch_bars(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
        timeframe: str = "1m",
    ) -> pd.DataFrame:
        if not self.supports(symbol):
            raise ValueError(f"{self.name} does not support {symbol.market_full}")
        # intraday contract (qs-eeg): minute-grain naive timestamps are ambiguous —
        # refuse them up front (before the key short-circuit) instead of silently
        # assuming UTC in _epoch.
        require_tz_aware(start, context=f"{self.name}.fetch_bars({symbol}) start")
        require_tz_aware(end, context=f"{self.name}.fetch_bars({symbol}) end")
        interval = _TF_MAP.get(timeframe)
        if interval is None:
            raise ValueError(f"Unsupported intraday timeframe: {timeframe}")
        if not self.api_key:
            logger.debug("EODHDIntradaySource: no api key, skipping {}", symbol)
            return empty_bars()

        code = eodhd_code(symbol)
        chunk = timedelta(days=_CHUNK_DAYS[timeframe])
        frames: list[pd.DataFrame] = []
        lo = start
        while lo < end:
            hi = min(lo + chunk, end)
            rows = self._get(code, interval, lo, hi)
            if rows:
                frames.append(_parse(rows, _TF_WIDTH[timeframe]))
            lo = hi
        if not frames:
            return empty_bars()
        return (
            pd.concat(frames)
            .drop_duplicates(subset=["ts"], keep="last")
            .sort_values("ts")
            .reset_index(drop=True)[_COLS]
        )

    def _get(self, code: str, interval: str, lo: datetime, hi: datetime) -> list[dict[str, Any]]:
        params: dict[str, str | int] = {
            "api_token": self.api_key,
            "interval": interval,
            "from": _epoch(lo),
            "to": _epoch(hi),
            "fmt": "json",
        }
        try:
            resp = requests.get(f"{_BASE}/{code}", params=params, timeout=self.timeout)
        except requests.RequestException as exc:
            # The message carries the request URL, and the URL carries ``api_token=<key>``
            # — a transport failure would otherwise write a LIVE key into the log (qs-wm55).
            logger.warning("EODHD intraday {} unreachable: {}", code, redact_secrets(str(exc)))
            return []
        if resp.status_code != 200:
            logger.warning("EODHD intraday {} -> HTTP {} (skipped)", code, resp.status_code)
            return []
        try:
            rows: list[dict[str, Any]] = resp.json()
        except ValueError:
            return []
        return rows or []


def _parse(rows: list[dict[str, Any]], bar_width: pd.Timedelta) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    out = pd.DataFrame(
        {
            # qs-3jxz: vendor `timestamp` is the bar's OPEN (empirically confirmed, see module
            # docstring) -- shift by one bar width to land on close, matching CONTEXT.md.
            "ts": pd.to_datetime(df["timestamp"], unit="s", utc=True) + bar_width,
            "open": pd.to_numeric(df["open"], errors="coerce"),
            "high": pd.to_numeric(df["high"], errors="coerce"),
            "low": pd.to_numeric(df["low"], errors="coerce"),
            "close": pd.to_numeric(df["close"], errors="coerce"),
            # to_numeric alone keeps int64 for an integer vendor field, which cannot hold NaN —
            # see the volume paragraph in quant.data.base.DataSource.
            "volume": pd.to_numeric(df["volume"], errors="coerce").astype("float64"),
        }
    )
    return out.dropna(subset=["open", "high", "low", "close"])[_COLS]


def _epoch(dt: datetime) -> int:
    # fetch_bars already rejected naive datetimes — no silent UTC assumption here
    return int(dt.timestamp())
