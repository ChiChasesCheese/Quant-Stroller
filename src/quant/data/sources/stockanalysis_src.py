"""stockanalysis.com daily-history adapter — the delisted-inclusive US equity bars source.

Why a fourteenth US equity adapter exists: **it serves tickers that no longer trade.**
Yahoo's v8 chart endpoint (:class:`~quant.data.sources.yahoo_chart_src.YahooChartSource`)
answers ``Not Found`` for a symbol that has been delisted, merged away, or renamed, and
``RawSource`` only speaks on fornax. Any *event study over a cohort defined in the past*
— post-IPO behaviour being the first one in this repo — therefore cannot be assembled
from either without survivorship bias: exactly the names that failed or got acquired are
the ones missing. This vendor keeps the dead ones' history, so the cohort can be
reconstructed whole.

Endpoint: ``GET /api/symbol/s/<CODE>/history?range=<R>&period=Daily`` →
``{"status": 200, "data": [{t, o, h, l, c, a, v, ch}, ...]}``, **newest first**, one row
per trading date. ``a`` is the dividend+split adjusted close; ``c`` is split-adjusted only.

Three vendor properties are load-bearing and are handled here rather than by callers:

* **``t`` is genuinely date-only** (``"2026-08-14"``), so a daily bar keys to that trading
  date's UTC midnight with nothing to normalize — unlike the Yahoo v8 adapter, which
  floors a session-*open* stamp to get there (qs-3jxz). This adapter's daily bars satisfy
  ``CONTEXT.md``'s convention by construction.
* **The IPO day itself is absent.** Verified against Yahoo on UBER / LYFT / RIVN / ARM /
  IPSC: every common date matches to <0.5% on the close, and the *only* date Yahoo has
  that this vendor lacks is the stock's first trading day. Post-IPO research here must
  therefore treat the first *observable* bar as day 1 and take the offer price (not a
  day-0 close) as its pre-trading anchor. Nothing is silently patched.
* **A remapped ticker answers with a redirect, not data.** ``WKME`` (WalkMe, acquired by
  SAP) returns ``{"status": 301, "destination": "/stocks/sap/"}``; following it would hand
  back the *acquirer's* history under the target's name. That is raised as
  :class:`SymbolRedirectedError` instead of being resolved — a fetch that quietly returns
  a different company's prices is the worst possible failure for an event study.

Ticker **reuse** is the remaining trap and is deliberately NOT handled here: ``CYT``
answers with Cytec Industries' 2005-2015 history even though the 2021 IPO of that ticker
was Cyteir Therapeutics. An adapter cannot know which company the caller meant — a bars
source keyed by ticker has no other identifier — so the guard belongs to the cohort
builder, which knows the expected listing date
(:func:`quant.data.ipo.pit.first_bar_matches_listing`).

Opt-in like the Yahoo adapter: never a ``data.source`` default in ``config/markets/*.yaml``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd
import requests

from quant.core.symbols import Symbol
from quant.data.base import DataSource, empty_bars

_BASE = "https://stockanalysis.com/api/symbol/s/{code}/history"
_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
_COLS = ["ts", "open", "high", "low", "close", "volume"]

#: Range tokens the vendor honours, longest first. ``MAX`` and ``20Y`` are accepted by the
#: endpoint but silently answer with **one year** of data, so they are not offered here —
#: a token that returns less history than it promises is a silent truncation, which is how
#: a "the IPO cohort starts in 2025" bug would look. ``10Y`` is the longest honest token
#: and in practice returns everything the vendor holds for a symbol.
_RANGE = "10Y"


class SymbolRedirectedError(RuntimeError):
    """The vendor maps this ticker onto a *different* symbol (merger / rename).

    Carries the destination so an archiver can record the remap in its receipt rather
    than dropping the name silently: "N of M cohort members were absorbed" is a fact
    about the cohort, not a fetch failure to swallow.
    """

    def __init__(self, code: str, destination: str) -> None:
        super().__init__(f"{code} is redirected to {destination!r} by stockanalysis.com")
        self.code = code
        self.destination = destination


class StockAnalysisSource(DataSource):
    name = "stockanalysis"
    supported_markets = ("us.stock",)

    def __init__(self, timeout: float = 30.0, adjusted: bool = True) -> None:
        self.timeout = timeout
        #: Default True (the opposite of the Yahoo adapter's default) because the only
        #: caller is research: ``CONTEXT.md`` makes ``adjusted`` mandatory for any
        #: return-bearing study, and a source whose *default* is the audit-only basis
        #: invites the wrong one by omission.
        self.adjusted = adjusted

    def fetch_bars(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
        timeframe: str = "1d",
    ) -> pd.DataFrame:
        if not self.supports(symbol):
            raise ValueError(f"{self.name} does not support {symbol.market_full}")
        if timeframe != "1d":
            raise ValueError(f"{self.name} serves daily bars only, got {timeframe!r}")
        payload = self._get(symbol.code)
        df = self._parse(payload, adjusted=self.adjusted)
        if df.empty:
            return df
        lo = pd.Timestamp(start if start.tzinfo else start.replace(tzinfo=UTC)).normalize()
        hi = pd.Timestamp(end if end.tzinfo else end.replace(tzinfo=UTC)).normalize()
        return df[(df["ts"] >= lo) & (df["ts"] <= hi)].reset_index(drop=True)

    def _get(self, code: str) -> dict[str, Any]:
        url = _BASE.format(code=code)
        resp = requests.get(
            url,
            params={"range": _RANGE, "period": "Daily"},
            headers={"User-Agent": _UA},
            timeout=self.timeout,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"stockanalysis history {resp.status_code} for {code}")
        body: dict[str, Any] = resp.json()
        status = body.get("status")
        if status == 301:
            raise SymbolRedirectedError(code, str(body.get("destination", "")))
        if status == 404:
            return {"data": []}  # unknown symbol → empty bars, per the DataSource contract
        if status != 200:
            raise RuntimeError(f"stockanalysis history status={status} for {code}")
        return body

    @staticmethod
    def _parse(payload: dict[str, Any], *, adjusted: bool = True) -> pd.DataFrame:
        rows = payload.get("data")
        # The endpoint answers with a bare list when range/period are supplied and a
        # {"data": [...], ...} envelope when they are not; accept both so a caller that
        # drops the params gets bars rather than silence.
        if isinstance(rows, dict):
            rows = rows.get("data")
        if not rows:
            return empty_bars()

        df = pd.DataFrame(rows)
        out = pd.DataFrame(
            {
                "ts": pd.to_datetime(df["t"], utc=True),
                "open": pd.to_numeric(df.get("o"), errors="coerce"),
                "high": pd.to_numeric(df.get("h"), errors="coerce"),
                "low": pd.to_numeric(df.get("l"), errors="coerce"),
                "close": pd.to_numeric(df.get("c"), errors="coerce"),
                "volume": pd.to_numeric(df.get("v"), errors="coerce").astype("float64"),
            }
        )
        if adjusted and "a" in df:
            adj = pd.to_numeric(df["a"], errors="coerce")
            # Same shape as the Yahoo adapter: scale the whole OHLC bar by adj/close so
            # the intrabar geometry survives. A zero/absent close cannot be scaled — leave
            # that bar on the as-traded basis rather than manufacturing an inf.
            ratio = (adj / out["close"]).replace([np.inf, -np.inf], np.nan).fillna(1.0)
            for col in ("open", "high", "low", "close"):
                out[col] = out[col] * ratio
        out = out.dropna(subset=["open", "high", "low", "close"])
        # Vendor ships newest-first; the contract is ascending + one row per ts.
        out = out.sort_values("ts", kind="stable").drop_duplicates("ts", keep="last")
        return out[_COLS].reset_index(drop=True)
