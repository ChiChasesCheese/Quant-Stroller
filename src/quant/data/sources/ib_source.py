"""ib_source -- Interactive Brokers as a first-class :class:`~quant.data.base.DataSource`.

qs-lve.19 wired IB for execution. This puts its market data behind the same seam every other
vendor uses, so ingest, panels and both engines reach IB bars without any of them learning that
IB exists. A bespoke fetch script would have worked for one dry run and been a second data path
forever after.

**Two IB-specific hazards handled here, both silent if ignored:**

* **IB pads the requested window.** A request for Jan-Mar 2025 came back with bars from
  2024-11-20 -- IB rounds up to its own duration units. Passing those through hands a backtest
  data from before its declared start, which is a look-ahead nothing downstream can see because
  the extra bars look completely ordinary. We clip to the requested range.
* **The exchange is part of the instrument identity.** ``AAPL`` alone is not an IB instrument;
  ``AAPL.NASDAQ`` is, and ``SPY`` lives on ``ARCA``. There is no rule mapping ticker to
  exchange, so an unmapped symbol is refused rather than resolved to a plausible guess -- a
  wrong exchange silently returns a different (or empty) series.

The fetch is injectable (``fetch_fn``) so the contract is testable with no gateway, matching how
the other vendor adapters in this package are tested.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.base import DataSource

#: Symbol code -> IB exchange. There is no derivable rule (SPY is ARCA, AAPL is NASDAQ, and an
#: ADR may be somewhere else entirely), so this is a lookup, and an unknown code is an error
#: rather than a guess. Extend as instruments are actually traded, not speculatively.
IB_EXCHANGES: dict[str, str] = {
    "SPY": "ARCA",
    "QQQ": "NASDAQ",
    "IWM": "ARCA",
    "DIA": "ARCA",
    "AAPL": "NASDAQ",
    "MSFT": "NASDAQ",
    "NVDA": "NASDAQ",
    "AMZN": "NASDAQ",
    "GOOGL": "NASDAQ",
    "META": "NASDAQ",
    "TSLA": "NASDAQ",
}

#: FX pairs route through IDEALPRO regardless of pair.
_FX_EXCHANGE = "IDEALPRO"

_COLUMNS = ["ts", "open", "high", "low", "close", "volume"]

#: Seconds between historical requests. IB's documented pacing is ~60 requests / 10 minutes,
#: so 11s keeps a sustained batch under it with margin. There is no error to react to when the
#: limit is crossed -- IB simply stops answering -- so the spacing has to be ours.
DEFAULT_MIN_REQUEST_INTERVAL = 11.0

#: Consecutive empty responses before we call it an outage rather than a data gap. A holiday
#: range legitimately returns nothing, so a couple in a row is normal; a run of them is what a
#: throttled connection looks like.
DEFAULT_EMPTY_STREAK_LIMIT = 3


class IBPacingSuspectedError(RuntimeError):
    """Consecutive empty responses that look like throttling, not absent data.

    Raised rather than returned, because the two are indistinguishable in the payload and the
    consequences are opposite: an empty window is a fact a backtest should model, while a
    throttled connection is an outage it must not mistake for one. IB's own signal is useless
    here -- past the limit it surfaces as ``Unable to resolve contract details``, a message
    about the CONTRACT for a problem about the RATE."""


#: IB bar-spec for the timeframes we ask for. IB's vocabulary is its own; an unmapped timeframe
#: must raise rather than silently fetch a different resolution.
_BAR_SPECS: dict[str, str] = {
    "1d": "1-DAY-LAST",
    "1h": "1-HOUR-LAST",
    "5m": "5-MINUTE-LAST",
    "1m": "1-MINUTE-LAST",
}


def instrument_id_for_symbol(symbol: Symbol) -> str:
    """Our :class:`Symbol` -> an IB instrument id such as ``AAPL.NASDAQ``.

    Refuses unmapped equity codes: a wrong exchange does not error at IB, it returns a
    different or empty series, and an empty series reads downstream as "no trading that
    week"."""
    if symbol.market_full == "fx.spot":
        return f"{symbol.code}.{_FX_EXCHANGE}"
    if symbol.market_full != "us.stock":
        raise ValueError(f"IBSource does not map {symbol.market_full}")
    try:
        return f"{symbol.code}.{IB_EXCHANGES[symbol.code]}"
    except KeyError:
        raise ValueError(
            f"no IB exchange mapped for {symbol.code!r}; the exchange is part of an IB "
            f"instrument's identity and cannot be inferred from the ticker — add it to "
            f"IB_EXCHANGES once the instrument is actually traded"
        ) from None


def bar_spec_for(timeframe: str) -> str:
    try:
        return _BAR_SPECS[timeframe]
    except KeyError:
        raise ValueError(
            f"timeframe {timeframe!r} has no IB bar spec (known: {sorted(_BAR_SPECS)}); "
            f"defaulting would silently fetch a different resolution"
        ) from None


class IBSource(DataSource):
    """Historical bars from a running IB Gateway (see ``scripts/ib_gateway.sh``)."""

    name = "ib"
    supported_markets = ("us.stock", "fx.spot")

    def __init__(
        self,
        *,
        fetch_fn: Callable[..., list[Any]] | None = None,
        host: str = "127.0.0.1",
        port: int = 4002,
        client_id: int = 51,
        min_request_interval: float = DEFAULT_MIN_REQUEST_INTERVAL,
        empty_streak_limit: int = DEFAULT_EMPTY_STREAK_LIMIT,
        _now: Callable[[], float] | None = None,
        _sleep: Callable[[float], None] | None = None,
    ) -> None:
        self._fetch_fn = fetch_fn
        self._host, self._port, self._client_id = host, port, client_id
        self._min_interval = float(min_request_interval)
        self._empty_streak_limit = int(empty_streak_limit)
        self._empty_streak = 0
        self._last_request_at: float | None = None
        # Injected so the throttle is testable without spending wall-clock seconds.
        import time as _time

        self._now = _now or _time.monotonic
        self._sleep = _sleep or _time.sleep
        # One client per source, built lazily — see _fetch_from_gateway for why constructing
        # one per call is fatal rather than merely wasteful.
        self._loop: Any = None
        self._client: Any = None

    def fetch_bars(
        self,
        symbol: Symbol,
        start: datetime,
        end: datetime,
        timeframe: str = "1d",
    ) -> pd.DataFrame:
        self._wait_for_pacing_slot()
        raw = (self._fetch_fn or self._fetch_from_gateway)(
            instrument_id=instrument_id_for_symbol(symbol),
            bar_spec=bar_spec_for(timeframe),
            start=start,
            end=end,
        )
        if not raw:
            self._empty_streak += 1
            if self._empty_streak >= self._empty_streak_limit:
                raise IBPacingSuspectedError(
                    f"{self._empty_streak} consecutive empty responses from IB "
                    f"(latest: {symbol}) — this is what pacing looks like, and an empty list "
                    f"is indistinguishable from a genuine no-trade window. Refusing to hand "
                    f"a backtest a hole that is really an outage; wait out the limit "
                    f"(~10 min) or raise min_request_interval."
                )
            return pd.DataFrame(columns=_COLUMNS)
        self._empty_streak = 0

        df = pd.DataFrame(
            {
                "ts": pd.to_datetime([b.ts_event for b in raw], unit="ns", utc=True),
                "open": [float(b.open) for b in raw],
                "high": [float(b.high) for b in raw],
                "low": [float(b.low) for b in raw],
                "close": [float(b.close) for b in raw],
                "volume": [float(b.volume) for b in raw],
            }
        )
        # Clip IB's padding: it rounds the request up to its own duration units and returns
        # bars from before `start`. See the module docstring.
        lo = (
            pd.Timestamp(start).tz_convert("UTC") if start.tzinfo else pd.Timestamp(start, tz="UTC")
        )
        hi = pd.Timestamp(end).tz_convert("UTC") if end.tzinfo else pd.Timestamp(end, tz="UTC")
        df = df[(df["ts"] >= lo) & (df["ts"] <= hi)]
        return df.sort_values("ts").reset_index(drop=True)[_COLUMNS]

    def _wait_for_pacing_slot(self) -> None:
        """Space requests. IB gives no error when the limit is crossed -- it just stops
        answering -- so waiting is the only way to stay under it."""
        if self._min_interval <= 0:
            self._last_request_at = self._now()
            return
        last = self._last_request_at
        if last is not None:
            elapsed = self._now() - last
            if elapsed < self._min_interval:
                self._sleep(self._min_interval - elapsed)
        self._last_request_at = self._now()

    def _fetch_from_gateway(
        self, *, instrument_id: str, bar_spec: str, start: datetime, end: datetime
    ) -> list[Any]:
        """Pull bars from a live gateway, reusing one client and one event loop.

        **The client is created once per source, not once per call.** Nautilus initialises its
        Rust logging subsystem on client construction, and that can only happen once per
        process -- a second construction panics with ``attempted to set a logger after the
        logging system was already initialized``. So the obvious shape (build a client, run,
        drop it) works exactly once and then takes the process down on the second symbol.
        Found by fetching two symbols in a row against the real gateway; no mocked fetch could
        have surfaced it. Reuse is also what IB's pacing limits want."""
        loop = self._loop_and_client()
        bars = loop.run_until_complete(
            self._client.request_bars(
                bar_specifications=[bar_spec],
                start_date_time=start.replace(tzinfo=None),
                end_date_time=end.replace(tzinfo=None),
                tz_name="UTC",
                contracts=[],
                instrument_ids=[instrument_id],
            )
        )
        return list(bars)

    def _loop_and_client(self) -> Any:
        """The one loop and one connected client this source owns (built on first use)."""
        import asyncio

        if self._loop is None:
            self._loop = asyncio.new_event_loop()
        if self._client is None:
            from ibapi.common import MarketDataTypeEnum
            from nautilus_trader.adapters.interactive_brokers.historical.client import (
                HistoricInteractiveBrokersClient,
            )

            self._client = HistoricInteractiveBrokersClient(
                host=self._host,
                port=self._port,
                client_id=self._client_id,
                # Delayed data needs no paid subscription. Real-time must be a deliberate
                # choice: a silent fallback to delayed while a strategy assumes real-time
                # produces a backtest-shaped lie.
                market_data_type=MarketDataTypeEnum.DELAYED_FROZEN,
                log_level="ERROR",
            )
            self._loop.run_until_complete(self._client.connect())
        return self._loop

    def close(self) -> None:
        """Release the loop this source owns. The gateway itself is managed separately
        (``scripts/ib_gateway.sh``) and deliberately outlives any one source."""
        if self._loop is not None:
            self._loop.close()
            self._loop, self._client = None, None
