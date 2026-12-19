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

**Raw bars are typed structurally, not as a bare ``Any`` (qs-jao4).** The classes below
(:class:`_RawBar`, :class:`_TaggedBar`) are :class:`~typing.Protocol` s, not Nautilus's own
``Bar`` -- a real Nautilus ``Bar`` satisfies them, and so does the ``SimpleNamespace`` stand-in
the adapter tests use, which is the whole point of the injectable ``fetch_fn`` seam above.
Pinning the parameter to Nautilus's own type would make that seam a lie (mypy would reject the
very test doubles the module docstring says this is designed around).

This module's one genuine ``nautilus_trader`` import, inside :func:`_request_panels`, reaches
``nautilus_trader.adapters.interactive_brokers.historical.client``, which itself imports
``ibapi`` at module scope -- both now sit at module scope here too (qs-k3ob): ``[ib]``
(``nautilus_trader[ib,docker]``) was promoted from an optional extra to a hard dependency, so
every install has ``ibapi`` present and there is no environment left for a lazy import to guard.

**qs-3jxz: this adapter reads ``ts_init``, not ``ts_event`` -- a real bar-timestamp
misalignment, not a documentation gap.** Verified by reading Nautilus's own IB integration
(``nautilus_trader/adapters/interactive_brokers/client/market_data.py``, installed package,
``_ib_bar_to_ts_event``/``_ib_bar_to_ts_init``/``_convert_ib_bar_date_to_unix_nanos``): IB's raw
``BarData.date`` is the bar's **start** (IB's own documented historical-bar convention); Nautilus
converts it to ``ts_event = start`` (its own docstring: "ts_event is set to the start of the bar
period") and ``ts_init = start + bar_duration`` (its own docstring: "ts_init is set to the end of
the bar period"). ``ts_init`` is therefore Nautilus's close-time field -- the one CONTEXT.md's
"bar-time" convention and ``tests/backtest/test_bar_timestamp_convention.py`` both key on. An
earlier revision of this module read ``ts_event`` (bar OPEN) in :meth:`IBSource.fetch_bars`,
:func:`bars_to_close_panel` and :func:`bars_to_panels` -- every IB-sourced bar was keyed one bar
width early. Fixed here; see the qs-3jxz PR description for the blast-radius check (no
registered book's golden decisions read IB data -- ``ib`` is not in ``config/markets/*.yaml``
``data.source``, and the only production readers are the forward-track scripts
(``scripts/us_book_forward_track.py``, ``scripts/ib_overnight_node.py``), not a pinned fixture).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime
from types import SimpleNamespace
from typing import Any, Protocol

import pandas as pd
from ibapi.common import MarketDataTypeEnum
from nautilus_trader.adapters.interactive_brokers.historical.client import (
    HistoricInteractiveBrokersClient,
)

from quant.core.symbols import Symbol
from quant.data.base import DataSource, empty_bars


class _RawBar(Protocol):
    """Structural shape :meth:`IBSource.fetch_bars` reads off one raw bar.

    Both ``ts_event`` (IB bar START, per Nautilus's IB integration) and ``ts_init`` (bar END /
    close, qs-3jxz) are required: the adapter keys bars on ``ts_init`` to match the close-time
    convention; ``ts_event`` is kept in the Protocol only because a real Nautilus ``Bar`` always
    carries both, not because this module reads it."""

    ts_event: int
    ts_init: int
    open: float
    high: float
    low: float
    close: float
    volume: float


class _BarTypeLike(Protocol):
    """Only ``instrument_id`` is read, and only via ``str()`` -- so it is typed as ``object``
    rather than pinned to Nautilus's own (Cython, unstubbed) ``InstrumentId``."""

    instrument_id: object


class _TaggedBar(_RawBar, Protocol):
    """A raw bar tagged with its instrument -- what one ``request_bars`` call returns, real or
    (in tests) a ``SimpleNamespace`` stand-in."""

    bar_type: _BarTypeLike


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
    # SPDR sector ETFs + TLT/GLD: added when us_diversified_book went to forward dry-run,
    # per the rule above (map an instrument when it is actually traded, not speculatively).
    "XLB": "ARCA",
    "XLE": "ARCA",
    "XLF": "ARCA",
    "XLI": "ARCA",
    "XLK": "ARCA",
    "XLP": "ARCA",
    "XLU": "ARCA",
    "XLV": "ARCA",
    "XLY": "ARCA",
    "GLD": "ARCA",
    "TLT": "NASDAQ",
    "JPM": "NYSE",
    "XOM": "NYSE",
    "JNJ": "NYSE",
    "V": "NYSE",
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

#: Seconds to let a fresh connection settle before the first request, per Nautilus's own
#: example ("Allow connection to stabilize"). Generous versus the doc's 2s because the farms
#: are what actually gate usability and they take longer than the socket.
SETTLE_SECONDS = 20.0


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
        fetch_fn: Callable[..., list[_RawBar]] | None = None,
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
            return empty_bars()
        self._empty_streak = 0

        df = pd.DataFrame(
            {
                # ts_init = bar CLOSE (qs-3jxz) -- ts_event is IB's bar-open, see module docstring.
                "ts": pd.to_datetime([b.ts_init for b in raw], unit="ns", utc=True),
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
        # IB re-sends bars across the padded windows described above, so a repeat is routine;
        # keep="last" on a stable sort keeps the most recently delivered copy (base.py).
        return (
            df.sort_values("ts", kind="stable")
            .drop_duplicates("ts", keep="last")
            .reset_index(drop=True)[_COLUMNS]
        )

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
    ) -> list[_RawBar]:
        """One-shot pull for a single symbol, via the same native batch path.

        Kept so :class:`IBSource` still satisfies the synchronous ``DataSource`` contract, but
        it is NOT the path a real pull should take: it pays a full connect + settle per symbol.
        Use :func:`fetch_ib_close_panel` for a universe -- ``request_bars`` accepts a list, and
        one request for everything is both the documented shape and what keeps IB's pacing
        limit out of reach."""
        import asyncio

        panel = asyncio.run(
            _request_panels(
                [instrument_id],
                start=start,
                end=end,
                bar_spec=bar_spec,
                host=self._host,
                port=self._port,
                client_id=self._client_id,
            )
        )
        panel = panel["close"]
        code = instrument_id.split(".")[0]
        if panel.empty or code not in panel.columns:
            return []
        col = panel[code].dropna()
        # `panel`'s index is already close-time (bars_to_panels keys on ts_init) -- carry it
        # into both fields so this synthetic bar satisfies _RawBar the same way a real one does;
        # fetch_bars reads .ts_init.
        return [
            SimpleNamespace(
                ts_event=int(ts.value),
                ts_init=int(ts.value),
                open=v,
                high=v,
                low=v,
                close=v,
                volume=0.0,
            )
            for ts, v in col.items()
        ]

    def close(self) -> None:
        """No-op: each pull owns its own event loop for its lifetime (``asyncio.run``), so
        there is nothing to release. The gateway is managed separately
        (``scripts/ib_gateway.sh``) and deliberately outlives any source."""
        return None


def instrument_ids_for(universe: Sequence[str]) -> list[str]:
    """Ticker list -> IB instrument ids. Refuses an unmapped code (see
    :func:`instrument_id_for_symbol` for why a guess is worse than an error)."""
    return [instrument_id_for_symbol(Symbol.parse(f"us.stock.{c}")) for c in universe]


def bars_to_close_panel(
    bars: Sequence[_TaggedBar], *, start: datetime, end: datetime
) -> pd.DataFrame:
    """Flat bar list from one ``request_bars`` -> wide close panel, one column per ticker.

    Clips IB's padding: it rounds a request up to its own duration units and returns bars from
    before the requested start, which would hand a backtest data from before its declared start
    -- a look-ahead nothing downstream can see, because the extra bars look ordinary.

    A symbol IB returned nothing for is simply ABSENT, never an all-NaN column: a silent NaN
    column would ride along in the book at zero weight with nobody seeing it drop out."""
    rows: dict[str, dict[pd.Timestamp, float]] = {}
    for b in bars:
        code = str(b.bar_type.instrument_id).split(".")[0]
        # ts_init = bar CLOSE (qs-3jxz) -- see module docstring.
        ts = pd.Timestamp(int(b.ts_init), unit="ns", tz="UTC")
        rows.setdefault(code, {})[ts] = float(b.close)
    if not rows:
        return pd.DataFrame()
    panel = pd.DataFrame({c: pd.Series(v) for c, v in sorted(rows.items())}).sort_index()
    lo = pd.Timestamp(start).tz_convert("UTC") if start.tzinfo else pd.Timestamp(start, tz="UTC")
    hi = pd.Timestamp(end).tz_convert("UTC") if end.tzinfo else pd.Timestamp(end, tz="UTC")
    return panel.loc[(panel.index >= lo) & (panel.index <= hi)]


def bars_to_panels(
    bars: Sequence[_TaggedBar], *, start: datetime, end: datetime
) -> dict[str, pd.DataFrame]:
    """Flat bar list -> ``{open, high, low, close, volume}`` wide panels sharing one index.

    A daily book that trades close->open marks on both, so the two must come from the SAME
    request: separate pulls double the pacing exposure and can straddle a data update, leaving
    open and close describing different snapshots of the same day."""
    fields = ("open", "high", "low", "close", "volume")
    acc: dict[str, dict[str, dict[pd.Timestamp, float]]] = {f: {} for f in fields}
    for b in bars:
        code = str(b.bar_type.instrument_id).split(".")[0]
        # ts_init = bar CLOSE (qs-3jxz) -- see module docstring.
        ts = pd.Timestamp(int(b.ts_init), unit="ns", tz="UTC")
        for f in fields:
            acc[f].setdefault(code, {})[ts] = float(getattr(b, f))
    if not acc["close"]:
        return {f: pd.DataFrame() for f in fields}

    lo = pd.Timestamp(start).tz_convert("UTC") if start.tzinfo else pd.Timestamp(start, tz="UTC")
    hi = pd.Timestamp(end).tz_convert("UTC") if end.tzinfo else pd.Timestamp(end, tz="UTC")
    out: dict[str, pd.DataFrame] = {}
    index: pd.Index | None = None
    for f in fields:
        df = pd.DataFrame({c: pd.Series(v) for c, v in sorted(acc[f].items())}).sort_index()
        df = df.loc[(df.index >= lo) & (df.index <= hi)]
        index = df.index if index is None else index
        out[f] = df.reindex(index)  # one shared index across fields, by construction
    return out


async def _request_panels(
    instrument_ids: Sequence[str],
    *,
    start: datetime,
    end: datetime,
    bar_spec: str = "1-DAY-LAST",
    host: str = "127.0.0.1",
    port: int = 4002,
    client_id: int = 51,
    settle: float = SETTLE_SECONDS,
) -> dict[str, pd.DataFrame]:
    """The documented Nautilus flow, once, for the whole universe.

    ``connect`` -> settle -> ONE ``request_bars`` with every instrument id -> panel. The batch
    is the point: N separate requests is how a universe pull earns a pacing violation, and IB
    answers a violation with silence rather than an error."""
    import asyncio

    client = HistoricInteractiveBrokersClient(
        host=host,
        port=port,
        client_id=client_id,
        # Delayed data needs no paid subscription. Real-time must be a deliberate choice: a
        # silent fallback while a strategy assumes real-time is a backtest-shaped lie.
        market_data_type=MarketDataTypeEnum.DELAYED_FROZEN,
        log_level="ERROR",
    )
    await client.connect()
    # IB's back-end farms (2104 usfarm / 2106 ushmds / 2158 secdefil) connect AFTER the socket.
    # A request issued before them hangs ~4 minutes and fails with "Unable to resolve contract
    # details" -- a message about the CONTRACT for a problem about READINESS. Nautilus's own
    # example does the same thing ("Allow connection to stabilize") and exposes no readiness
    # API, so waiting is the documented answer rather than something to invent around.
    await asyncio.sleep(settle)
    bars = await client.request_bars(
        bar_specifications=[bar_spec],
        start_date_time=start.replace(tzinfo=None),
        end_date_time=end.replace(tzinfo=None),
        tz_name="America/New_York",
        contracts=[],
        instrument_ids=list(instrument_ids),
    )
    return bars_to_panels(list(bars), start=start, end=end)


def fetch_ib_panels(
    universe: Sequence[str], *, start: datetime, end: datetime, **kwargs: Any
) -> dict[str, pd.DataFrame]:
    """Synchronous entry point: one connect, one request, one loop, for a whole universe.

    ``asyncio.run`` owns the loop for the call's lifetime, so the client is never driven by a
    loop it was not constructed on -- a mismatch that silently returned empty lists and was
    indistinguishable from IB having no data."""
    import asyncio

    return asyncio.run(
        _request_panels(instrument_ids_for(universe), start=start, end=end, **kwargs)
    )


def fetch_ib_close_panel(
    universe: Sequence[str], *, start: datetime, end: datetime, **kwargs: Any
) -> pd.DataFrame:
    """Close-only convenience over :func:`fetch_ib_panels`."""
    return fetch_ib_panels(universe, start=start, end=end, **kwargs)["close"]
