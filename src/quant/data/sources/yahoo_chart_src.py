"""Yahoo Finance v8 chart endpoint data source for US equities, FX and crypto.

Talks to ``query{1,2}.finance.yahoo.com/v8/finance/chart`` directly over plain
``requests`` instead of going through the ``yfinance`` library. yfinance's
crumb/cookie handshake gets HTTP 429'd under light load; the raw v8 JSON
endpoint only needs a browser ``User-Agent`` and is not rate-limited the same
way. Single JSON host, no API key — easy to allowlist in a locked-down sandbox.

**qs-3jxz bar-timestamp DECISION: excluded, not normalized.** Both bar shapes here violate
CONTEXT.md's close-time convention and are NOT shifted:

* daily/weekly bars are documented (below, ``fetch_bars``) as vendor-stamped at the session
  OPEN, then floored to a trading-date midnight for dedup against ``YFinanceSource`` -- this
  happens to land on the same UTC-midnight value every daily raw/bars/panel producer uses, but
  arrives there by flooring an open-time stamp, not from a genuinely date-only vendor field;
* intraday bars keep the vendor's OPEN-time stamp completely unshifted.

This adapter is a CLI-selectable / opt-in convenience (``--source yahoo``) and is **never** a
market's registry default: confirmed by reading every ``config/markets/*.yaml`` (only
``raw``/``jqdata``/``ccxt``/``polymarket`` are configured as a ``data.source``). Because
exclusion costs nothing structurally, do not add ``source: yahoo`` to any market yaml without
first fixing both shapes above -- the ticket's own priority order treats an opt-in adapter this
way as cheaper to exclude than to normalize."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pandas as pd
import requests

from quant.core.symbols import Symbol
from quant.data.base import DataSource, empty_bars

# Yahoo v8 interval tokens. Mirrors YFinanceSource so timeframes are swappable.
_TF_MAP = {
    "1m": "1m",
    "5m": "5m",
    "15m": "15m",
    "1h": "60m",
    "1d": "1d",
    "1w": "1wk",
}

_HOSTS = ("query1.finance.yahoo.com", "query2.finance.yahoo.com")
_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
_COLS = ["ts", "open", "high", "low", "close", "volume"]


def yahoo_code(symbol: Symbol) -> str:
    """The v8 ticker for a Symbol — the canonical repo code translated, or passed through.

    The point is that **one Symbol works on both this adapter and ``RawSource``**, so a study
    can switch vendors with a flag instead of carrying two ticker tables. The canonical codes
    are the EODHD/raw ones (``AAPL``, ``EURUSD``, ``BTC/USDT`` — see
    ``quant.data.sources.eodhd_intraday_src.eodhd_code``), and each market's translation is:

    * ``us.stock`` — identical on both sides, verbatim;
    * ``fx.spot`` — Yahoo suffixes majors with ``=X``: ``EURUSD -> EURUSD=X``. A code that
      already carries the suffix is left alone, so old call sites keep working;
    * ``crypto.spot`` — ``BTC/USDT -> BTC-USD``. This one is an **approximation worth stating**:
      Yahoo prices crypto against USD, so a USDT/USDC-quoted pair is served as its USD-quoted
      twin. The two differ by the stablecoin's own peg deviation (basis points in normal times,
      more in a depeg) — fine for a trend/bar-shape study, NOT fine for a basis or funding
      study, which must use the venue's own quote via ``CCXTSource``.
    """
    if symbol.market_full == "crypto.spot" and "/" in symbol.code:
        base, quote = symbol.code.split("/", 1)
        stable = {"USD", "USDT", "USDC", "BUSD", "TUSD", "DAI"}
        return f"{base.upper()}-{'USD' if quote.upper() in stable else quote.upper()}"
    if symbol.market_full == "fx.spot" and not symbol.code.endswith("=X"):
        return f"{symbol.code}=X"
    return symbol.code


class YahooChartSource(DataSource):
    name = "yahoo_chart"
    supported_markets = ("us.stock", "fx.spot", "crypto.spot")

    def __init__(self, timeout: float = 15.0, adjusted: bool = False) -> None:
        self.timeout = timeout
        # adjusted=True scales OHLC by adjclose/close (Yahoo's close is already
        # split-adjusted; this adds dividend adjustment → total-return prices).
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
        interval = _TF_MAP.get(timeframe)
        if interval is None:
            raise ValueError(f"Unsupported timeframe: {timeframe}")

        params: dict[str, str | int] = {
            "period1": _epoch(start),
            "period2": _epoch(end),
            "interval": interval,
            "events": "div,splits",
        }
        payload = self._get(yahoo_code(symbol), params)
        df = self._parse(payload, adjusted=self.adjusted)
        # Daily/weekly v8 bars are stamped at the session open (e.g. 14:30 UTC for
        # US equities). Floor to the trading-date midnight (UTC) so they key
        # identically to YFinanceSource in DuckDB — otherwise the same bar from the
        # two sources double-writes under different ts. Intraday bars keep their time.
        if timeframe in {"1d", "1w"} and not df.empty:
            df["ts"] = df["ts"].dt.normalize()
            # The dedup MUST be here and not in _parse (qs-e1nu.21). This adapter is the only
            # one that *manufactures* a duplicate: two v8 bars on the same date carry distinct
            # timestamps (14:30 and 20:00) all the way out of _parse, where a drop_duplicates
            # would remove zero rows — normalize() above is what collapses them onto one date
            # key. keep="last" per the base.py contract; _parse's sort is stable, so ties are
            # still in Yahoo's own order here.
            df = df.drop_duplicates("ts", keep="last").reset_index(drop=True)
        return df

    def _get(self, code: str, params: dict[str, str | int]) -> dict[str, Any]:
        """Hit v8 chart; fall back from query1 to query2 on transport error.

        Yahoo answers a 4xx with a JSON error body when the *symbol is valid but has
        no data in the requested range* (e.g. a pre-listing head gap) — that's an empty
        result, not a failure, so it returns an empty payload instead of raising.
        Only genuine transport/server errors propagate as RuntimeError."""
        last_err: Exception | None = None
        for host in _HOSTS:
            url = f"https://{host}/v8/finance/chart/{code}"
            try:
                resp = requests.get(
                    url, params=params, headers={"User-Agent": _UA}, timeout=self.timeout
                )
            except requests.RequestException as exc:  # network/transport — try next host
                last_err = exc
                continue
            if resp.status_code == 200:
                data: dict[str, Any] = resp.json()
                return data
            if resp.status_code in (400, 404) and _is_no_data(resp):
                return {"chart": {"result": None, "error": None}}  # → empty bars
            last_err = requests.HTTPError(f"{resp.status_code} for {url}")
        raise RuntimeError(f"Yahoo v8 chart unreachable for {code}: {last_err}")

    @staticmethod
    def _parse(payload: dict[str, Any], *, adjusted: bool = False) -> pd.DataFrame:
        chart = payload.get("chart") or {}
        if chart.get("error"):
            raise ValueError(f"Yahoo v8 chart error: {chart['error']}")
        results = chart.get("result")
        if not results:
            return empty_bars()
        result = results[0]
        timestamps = result.get("timestamp") or []
        if not timestamps:
            return empty_bars()
        quote = result["indicators"]["quote"][0]

        df = pd.DataFrame(
            {
                "ts": pd.to_datetime(timestamps, unit="s", utc=True),
                "open": quote.get("open"),
                "high": quote.get("high"),
                "low": quote.get("low"),
                "close": quote.get("close"),
                # float64 even though v8 ships an integer share count: int64 cannot hold NaN,
                # so "no volume figure for this bar" would have no expressible value (base.py).
                "volume": pd.to_numeric(quote.get("volume"), errors="coerce").astype("float64"),
            }
        )
        if adjusted:
            adj = (result["indicators"].get("adjclose") or [{}])[0].get("adjclose")
            if adj is not None:
                ratio = pd.Series(adj, index=df.index) / df["close"]
                for col in ("open", "high", "low", "close"):
                    df[col] = df[col] * ratio
        # Yahoo emits null OHLC for halted/non-trading bars — drop them.
        df = df.dropna(subset=["open", "high", "low", "close"])
        # stable so the daily dedup in fetch_bars (which runs AFTER normalize()) still sees
        # Yahoo's own ordering among bars that will share a date key.
        return df[_COLS].sort_values("ts", kind="stable").reset_index(drop=True)


def _is_no_data(resp: requests.Response) -> bool:
    """True if a 4xx response is Yahoo's 'no data in range / not found' error."""
    try:
        err = (resp.json().get("chart") or {}).get("error") or {}
    except ValueError:
        return False
    blob = f"{err.get('code', '')} {err.get('description', '')}".lower()
    return any(k in blob for k in ("no data", "not found", "doesn't exist", "does not exist"))


def _epoch(dt: datetime) -> int:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return int(dt.timestamp())
