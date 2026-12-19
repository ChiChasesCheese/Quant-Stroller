"""EODHD daily EOD source — ``/api/eod``, including delisted tickers.

Same ``DataSource`` contract as the other daily sources (``fetch_bars ->
[ts, open, high, low, close, volume]`` tz-aware UTC, sorted, deduped), talking to
EODHD's EOD route. Two properties make it the survivorship/audit workhorse
(measured 2026-07-05, see ``DATA_SOURCES_REPORT.html`` §1):

* **delisted coverage** — LEH/ENRNQ return full history, so the sp500 PIT wide
  universe is fetchable (Yahoo purges bankrupt names);
* **spinoff-correct adjustment** — MO's Kraft/PMI spinoff days are adjusted
  (Yahoo books phantom -22%/-70% crashes), making this the independent second
  source for ``health.cross_source_reconcile``.

``close`` column semantics (measured 2026-07-06, don't trust vendor docs here):
EODHD's ``close`` is the **raw as-traded print** — NOT split-adjusted (WMT shows a
phantom -66% "return" across its 2024-02-26 3:1 split), while Yahoo's close is
split-adjusted. **Research use must pass ``adjusted=True``** (vendor
``adjusted_close``: splits + dividends + spinoffs folded, no phantom moves) or
split-correct the raw close via ``/api/splits``. The default stays the vendor-
verbatim close because L1 adapters don't invent data — callers choose the basis.
The bars-baseline cache (``quant.data.provision``) uses ``adjusted=True``.

Symbol mapping reuses :func:`quant.data.sources.eodhd_intraday_src.eodhd_code`
(``us.stock.AAPL -> AAPL.US`` etc.). Key from ``settings().eodhd_api_key``; an
empty key short-circuits with no network call, like the intraday source."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd
import requests
from loguru import logger

from quant.config import redact_exception_chain, settings
from quant.core.symbols import Symbol
from quant.data.base import DataSource, empty_bars
from quant.data.sources.eodhd_intraday_src import eodhd_code

_BASE = "https://eodhd.com/api/eod"
_COLS = ["ts", "open", "high", "low", "close", "volume"]


class EODHDEODSource(DataSource):
    name = "eodhd_eod"
    supported_markets = ("us.stock", "crypto.spot", "fx.spot")

    def __init__(
        self, api_key: str | None = None, timeout: float = 30.0, adjusted: bool = False
    ) -> None:
        self.api_key = api_key if api_key is not None else settings().eodhd_api_key
        self.timeout = timeout
        self.adjusted = adjusted

    def fetch_bars(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
        timeframe: str = "1d",
    ) -> pd.DataFrame:
        if timeframe != "1d":
            raise ValueError(f"EODHDEODSource is daily-only (1d), got {timeframe!r}")
        code = eodhd_code(symbol)  # raises for unsupported markets (e.g. cn.stock)
        if not self.api_key:
            logger.warning("EODHD_API_KEY empty — eodhd_eod returns no bars")
            return empty_bars()
        try:
            resp = requests.get(
                f"{_BASE}/{code}",
                params={
                    "api_token": self.api_key,
                    "fmt": "json",
                    "period": "d",
                    "from": f"{start:%Y-%m-%d}",
                    "to": f"{end:%Y-%m-%d}",
                },
                timeout=self.timeout,
            )
            if resp.status_code == 404:  # unknown symbol -> no data, not an error
                return empty_bars()
            resp.raise_for_status()
        except requests.RequestException as exc:
            # Every requests failure mode puts the request URL in its message, and ours
            # carries ``api_token=<key>`` (qs-wm55). The catch is deliberately the *base*
            # class, not ``HTTPError``: a transport failure (``ConnectionError`` wrapping
            # urllib3's ``MaxRetryError``) leaks the same query string and fires while the
            # key is still LIVE — a worse disclosure than the 401 that motivated this.
            #
            # Redact in place and re-raise bare, rather than raising a fresh exception
            # ``from None``: a replacement leaves the untouched original hanging off
            # ``__context__``, where suppression only hides it from the default printer —
            # anything that walks the chain still reads the key back out.
            #
            # The **whole chain**, not just ``exc``: ``HTTPAdapter.send`` raises
            # ``ConnectionError(e)`` from inside ``except MaxRetryError as e``, so urllib3's
            # original — the one actually holding ``api_token=<key>`` — hangs off
            # ``__context__`` one hop down. Rewriting this exception's ``args`` left that hop
            # printing the key in full (qs-e1nu.18 N1; measured against a real transport
            # failure: 0 hits at the top level, 1 on the rendered chain).
            redact_exception_chain(exc)
            raise
        rows: list[dict[str, Any]] = resp.json()
        if not rows:
            return empty_bars()
        df = pd.DataFrame(rows)
        raw_close = pd.to_numeric(df["close"], errors="coerce")
        ohl = {c: pd.to_numeric(df[c], errors="coerce") for c in ("open", "high", "low")}
        close = raw_close
        if self.adjusted:
            # ``adjusted_close`` folds splits/dividends/spinoffs but the vendor leaves
            # open/high/low as raw prints. Returning one adjusted and three raw columns
            # puts a single bar on two price bases — mixing them (overnight =
            # open/close.shift(1)) then manufactures enormous phantom returns. Rescale
            # by the same factor, matching ``quant.data.raw`` (basis="adjusted").
            close = pd.to_numeric(df["adjusted_close"], errors="coerce")
            scale = close / raw_close.replace(0.0, pd.NA)
            ohl = {c: s * scale for c, s in ohl.items()}
        out = pd.DataFrame(
            {
                "ts": pd.to_datetime(df["date"], utc=True),
                "open": ohl["open"],
                "high": ohl["high"],
                "low": ohl["low"],
                "close": close,
                "volume": pd.to_numeric(df["volume"], errors="coerce").astype("float64"),
            }
        )
        out = out.dropna(subset=["open", "high", "low", "close"])
        return out.drop_duplicates(subset=["ts"]).sort_values("ts").reset_index(drop=True)[_COLS]
