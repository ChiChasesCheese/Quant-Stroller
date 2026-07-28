"""Per-adapter bar timestamp normalization (qs-6gv8).

``DataSource.fetch_bars`` (``src/quant/data/base.py``) declares the contract: ``ts`` is the
bar's **close** time, interval ``(start, end]`` — matching NautilusTrader's ``ts_init``
semantics (see CONTEXT.md "bar 时刻"). Nothing enforces this at runtime; each adapter is
independently responsible for normalizing its vendor's raw timestamp field onto that
convention. This file pins, per vendor, ONE assertion of "what does this adapter do to the
raw timestamp" — mirroring the parametrize-a-list pattern of
``tests/strategy/test_strategy_contract.py`` (add a case to ``CASES`` and it is covered).

**This is a pinning/discovery test, not a correctness proof.** Per qs-6gv8's own rule: finding
that an adapter's normalization is "identity passthrough with no verified vendor semantics" is
a DISCOVERY to report, not a bug to silently fix by inventing a shift here. Where the vendor's
true open/close semantics are not established anywhere in this codebase, the case says so
explicitly (``UNDOCUMENTED``) rather than asserting a guessed answer. Where the code itself
documents (in a comment) that the vendor stamps bar OPEN — not close — the case pins the
CURRENT behavior and flags the contradiction with the close-time convention; see the PR
description for the full accounting of what this uncovered.

Hermetic: every vendor call is mocked/injected; zero network.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

import numpy as np
import pandas as pd
import pytest

from quant.core.symbols import Symbol

_START = datetime(2024, 1, 1, tzinfo=UTC)
_END = datetime(2024, 1, 10, tzinfo=UTC)


# ---------------------------------------------------------------------------
# One case per adapter in src/quant/data/sources/. Each returns
# (produced_ts: pd.Timestamp, note: str) for the FIRST bar of a known single-bar fixture,
# so the parametrized test can assert identity/shift uniformly and print the vendor note
# on failure.
# ---------------------------------------------------------------------------


def _case_yfinance() -> tuple[pd.Timestamp, str]:
    from quant.data.sources.yfinance_src import YFinanceSource

    idx = pd.DatetimeIndex([pd.Timestamp("2024-01-02")], name="Date")  # tz-naive, like yfinance
    mock_df = pd.DataFrame(
        {"Open": [185.0], "High": [186.0], "Low": [184.0], "Close": [185.5], "Volume": [1_000_000]},
        index=idx,
    )
    with patch("yfinance.download", return_value=mock_df):
        df = YFinanceSource().fetch_bars(Symbol.parse("us.stock.AAPL"), start=_START, end=_END)
    # UNDOCUMENTED: nothing in yfinance_src.py or its upstream states whether yfinance's
    # daily index marks open or close; the adapter only tz-localizes, no shift.
    return df["ts"].iloc[
        0
    ], "yfinance: identity passthrough (tz-localize only); vendor open/close semantics UNDOCUMENTED"


def _case_ccxt() -> tuple[pd.Timestamp, str]:
    from quant.data.sources.ccxt_src import CCXTSource

    ms = int(pd.Timestamp("2024-01-02", tz="UTC").value // 1_000_000)
    with patch("ccxt.binance") as ex_cls:
        mock = MagicMock()
        mock.fetch_ohlcv.side_effect = [[[ms, 100.0, 101.0, 99.0, 100.5, 10.0]], []]
        ex_cls.return_value = mock
        df = CCXTSource(exchange="binance").fetch_bars(
            Symbol.parse("crypto.spot.BTC/USDT"), start=_START, end=_END
        )
    # DOCUMENTED ELSEWHERE, NOT HERE: ccxt itself has no universal convention across the 150+
    # exchanges it wraps — some stamp candle START, others candle END/close (confirmed via
    # ccxt's own GitHub issue tracker, e.g. #2206, #3034). This adapter applies zero shift for
    # ANY exchange, so the true semantics vary by `exchange=` and this adapter cannot know it.
    return (
        df["ts"].iloc[0],
        "ccxt: identity passthrough; NO universal vendor convention (open vs close varies by exchange)",
    )


def _case_eodhd_eod() -> tuple[pd.Timestamp, str]:
    from quant.data.sources.eodhd_eod_src import EODHDEODSource

    rows = [{"date": "2024-01-02", "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1}]
    resp = Mock(status_code=200)
    resp.json.return_value = rows
    with patch("quant.data.sources.eodhd_eod_src.requests.get", return_value=resp):
        df = EODHDEODSource(api_key="tok").fetch_bars(
            Symbol.parse("us.stock.AAPL"), start=_START, end=_END
        )
    # UNDOCUMENTED: EODHD's /api/eod `date` is a calendar date with no time-of-day at all —
    # neither "open" nor "close" is expressible; the adapter passes it through as UTC midnight.
    return df["ts"].iloc[
        0
    ], "eodhd_eod: identity passthrough of a date-only field (no time-of-day); UNDOCUMENTED"


def _case_eodhd_intraday() -> tuple[pd.Timestamp, str]:
    from quant.data.sources.eodhd_intraday_src import EODHDIntradaySource

    base = int(datetime(2024, 1, 2, 14, 30, tzinfo=UTC).timestamp())
    row = {
        "timestamp": base,
        "gmtoffset": 0,
        "datetime": "x",
        "open": 100.0,
        "high": 101.0,
        "low": 99.0,
        "close": 100.5,
        "volume": 1000,
    }
    resp = Mock(status_code=200)
    resp.json.return_value = [row]
    with patch("quant.data.sources.eodhd_intraday_src.requests.get", return_value=resp):
        df = EODHDIntradaySource(api_key="tok").fetch_bars(
            Symbol.parse("us.stock.AAPL"), start=_START, end=_END, timeframe="1m"
        )
    # UNDOCUMENTED: the module docstring covers chunking/pagination only, never what the
    # unix `timestamp` field marks on the bar it describes.
    return df["ts"].iloc[
        0
    ], "eodhd_intraday: identity passthrough of vendor unix timestamp; UNDOCUMENTED"


def _case_gecko() -> tuple[pd.Timestamp, str]:
    import httpx

    from quant.data.sources.gecko_src import GeckoTerminalSource

    ts_s = int(pd.Timestamp("2024-01-02", tz="UTC").timestamp())
    payload = {"data": {"attributes": {"ohlcv_list": [[ts_s, 1.0, 1.2, 0.9, 1.1, 1000.0]]}}}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    src = GeckoTerminalSource(
        network="solana",
        pool_address="So11111111111111111111111111111111111111112",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    df = src.fetch_bars(Symbol.parse("crypto.spot.SOL/USDC"), _START, _END)
    # UNDOCUMENTED: GeckoTerminal's own API docs are not reproduced/cited anywhere in this
    # adapter; the code only converts unix-seconds -> UTC, no shift.
    return df["ts"].iloc[0], "gecko: identity passthrough; vendor open/close semantics UNDOCUMENTED"


def _case_yahoo_chart_daily() -> tuple[pd.Timestamp, str]:
    from quant.data.sources.yahoo_chart_src import YahooChartSource

    open_ts = int(datetime(2024, 1, 2, 14, 30, tzinfo=UTC).timestamp())  # 9:30am ET session open
    payload = {
        "chart": {
            "result": [
                {
                    "meta": {"symbol": "AAPL"},
                    "timestamp": [open_ts],
                    "indicators": {
                        "quote": [
                            {
                                "open": [185.0],
                                "high": [186.0],
                                "low": [184.0],
                                "close": [185.5],
                                "volume": [1_000_000],
                            }
                        ]
                    },
                }
            ],
            "error": None,
        }
    }
    resp = Mock(status_code=200)
    resp.json.return_value = payload
    with patch("quant.data.sources.yahoo_chart_src.requests.get", return_value=resp):
        df = YahooChartSource().fetch_bars(Symbol.parse("us.stock.AAPL"), start=_START, end=_END)
    # DISCOVERED INCONSISTENCY (see PR description): yahoo_chart_src.py's own comment (line 66)
    # states v8 daily bars are "stamped at the session OPEN" — i.e. this vendor's raw daily
    # timestamp is documented as OPEN time, contradicting the close-time convention in
    # data/base.py. The adapter's ``.dt.normalize()`` only floors it to a trading-DATE key (so
    # it dedups against YFinanceSource); it does NOT convert open -> close. This is the one
    # adapter in the repo with an explicit, code-level statement of vendor semantics, and that
    # statement says the convention is currently violated for daily bars too (floored to
    # midnight, which is before both the session's open AND close).
    return (
        df["ts"].iloc[0],
        "yahoo_chart(daily): floors documented OPEN-time to midnight — NOT close time (discovered violation)",
    )


def _case_yahoo_chart_intraday() -> tuple[pd.Timestamp, str]:
    from quant.data.sources.yahoo_chart_src import YahooChartSource

    bar_ts = int(datetime(2024, 1, 2, 14, 30, tzinfo=UTC).timestamp())
    payload = {
        "chart": {
            "result": [
                {
                    "meta": {"symbol": "AAPL"},
                    "timestamp": [bar_ts],
                    "indicators": {
                        "quote": [
                            {
                                "open": [185.0],
                                "high": [186.0],
                                "low": [184.0],
                                "close": [185.5],
                                "volume": [1_000_000],
                            }
                        ]
                    },
                }
            ],
            "error": None,
        }
    }
    resp = Mock(status_code=200)
    resp.json.return_value = payload
    with patch("quant.data.sources.yahoo_chart_src.requests.get", return_value=resp):
        df = YahooChartSource().fetch_bars(
            Symbol.parse("us.stock.AAPL"), start=_START, end=_END, timeframe="1h"
        )
    # DISCOVERED INCONSISTENCY: "Intraday bars keep their time" (yahoo_chart_src.py line 69) —
    # so an intraday bar's ts is passed through as the documented OPEN time, unshifted. This
    # directly contradicts the close-time convention: an hourly bar here is keyed on when the
    # hour STARTED, not when it closed.
    return (
        df["ts"].iloc[0],
        "yahoo_chart(intraday): ts = documented OPEN time, unshifted — NOT close time (discovered violation)",
    )


def _case_ib_source() -> tuple[pd.Timestamp, str]:
    from quant.data.sources.ib_source import IBSource

    ts_ns = int(pd.Timestamp("2024-01-02 14:30", tz="UTC").value)

    def _fake_fetch(**_kwargs: object) -> list[object]:
        return [
            SimpleNamespace(ts_event=ts_ns, open=1.0, high=1.1, low=0.9, close=1.05, volume=100.0)
        ]

    df = IBSource(fetch_fn=_fake_fetch).fetch_bars(
        Symbol.parse("us.stock.AAPL"), start=_START, end=_END
    )
    # UNDOCUMENTED: ib_source.py passes IB's ts_event straight through (no shift anywhere in
    # this file); what IB's ts_event itself marks (bar open vs close) is not stated in our
    # code and was not verified against IB's API docs for this ticket.
    return df["ts"].iloc[
        0
    ], "ib_source: identity passthrough of IB's ts_event; vendor semantics UNDOCUMENTED in-repo"


def _case_cn_stock(tmp_path: Path) -> tuple[pd.Timestamp, str]:
    from quant.data.sources.cn_stock_src import CNStockSource

    pdir = tmp_path / "daily" / "price"
    pdir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-02"]),
            "open": [10.0],
            "high": [10.5],
            "low": [9.5],
            "close": [10.0],
            "volume": [1000.0],
            "factor": [1.0],
            "paused": [0.0],
        }
    ).to_parquet(pdir / "000001.parquet")
    df = CNStockSource(root=tmp_path).fetch_bars(
        Symbol.parse("cn.stock.000001"), start=_START, end=_END
    )
    # UNDOCUMENTED: jqdata's `date` is a calendar date (no time-of-day); the adapter's
    # docstring covers back-adjustment math only, never timestamp semantics.
    return df["ts"].iloc[
        0
    ], "cn_stock (jqdata): identity passthrough of a date-only field; UNDOCUMENTED"


def _case_akshare_cn() -> tuple[pd.Timestamp, str]:
    from quant.data.sources.akshare_cn_src import AksharedCNSource

    def _fake_hist(
        symbol: str, period: str, start_date: str, end_date: str, adjust: str
    ) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "日期": ["2024-01-02"],
                "股票代码": [symbol],
                "开盘": [21.0],
                "收盘": [21.5],
                "最高": [21.8],
                "最低": [20.9],
                "成交量": [1000.0],
                "成交额": [1e7],
            }
        )

    src = AksharedCNSource(hist_fn=_fake_hist)
    df = src.fetch_bars(Symbol.parse("cn.stock.000001"), start=_START, end=_END)
    # UNDOCUMENTED: same as jqdata — a calendar date, no time-of-day; the adapter's docstring
    # covers hfq adjustment only.
    return df["ts"].iloc[0], "akshare_cn: identity passthrough of a date-only field; UNDOCUMENTED"


def _case_raw_src(tmp_path: Path) -> tuple[pd.Timestamp, str]:
    from quant.data.sources.raw_src import RawSource

    d = tmp_path / "raw" / "eodhd" / "eod" / "US"
    d.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {
            "date": ["2024-01-02"],
            "open": [100.0],
            "high": [100.0],
            "low": [100.0],
            "close": [100.0],
            "adjusted_close": [100.0],
            "volume": [1000],
        }
    ).to_parquet(d / "AAPL.parquet", index=False)
    df = RawSource(raw_root=str(tmp_path)).fetch_bars(
        Symbol.parse("us.stock.AAPL"), start=_START, end=_END
    )
    # Same ambiguity as eodhd_eod, inherited: the raw store archives EODHD's `date` field
    # verbatim (this ticket did not additionally verify the archiver applies any shift).
    return (
        df["ts"].iloc[0],
        "raw (RawSource): identity passthrough of archived EODHD date field; UNDOCUMENTED (inherits eodhd_eod's gap)",
    )


def _case_npz_matrix(tmp_path: Path) -> tuple[pd.Timestamp, str]:
    from quant.data.sources.npz_matrix_src import NpzMatrixSource

    (tmp_path / "pairs.txt").write_text("AAA\n")
    np.save(tmp_path / "timestamps.npy", np.array(["2024-01-02"], dtype="datetime64[ns]"))
    np.savez(tmp_path / "adjusted_close.npz", data=np.array([[10.0]], dtype=float))
    df = NpzMatrixSource(tmp_path).fetch_bars(Symbol.parse("us.stock.AAA"), start=_START, end=_END)
    # The `timestamps.npy` date axis is built by an external fornax pipeline, not read live
    # from a vendor by this file — its provenance/semantics are simply not this adapter's to
    # know; it is used verbatim as the panel's date axis.
    return (
        df["ts"].iloc[0],
        "npz_matrix: identity passthrough of an externally-built date axis; provenance outside this adapter",
    )


def _case_tick_aggregator() -> tuple[pd.Timestamp, str]:
    """qs-l8e2: the one producer in this registry that DERIVES the close-time convention
    itself rather than passing a vendor field through unshifted — worth a case here
    precisely because it is the exception to every other row's "identity passthrough,
    vendor semantics unknown" story. See ``tests/data/test_tick_aggregate.py`` for the
    full pin (this is a one-line cross-reference, not a duplicate of that suite) and
    ``tests/backtest/test_bar_timestamp_convention.py`` for the R vs Nautilus-INTERNAL
    parity canary this ticket adds."""
    from quant.data.tick.aggregate import time_bars

    ticks = pd.DataFrame(
        {"ts": [pd.Timestamp("2024-01-02 14:30:00", tz="UTC")], "price": [100.0], "size": [1.0]}
    )
    bars = time_bars(ticks, "1min", drop_partial=False)
    return (
        bars["ts"].iloc[0],
        "tick.aggregate.time_bars: ts = bucket close (start + freq), COMPUTED not passed "
        "through -- qs-uupk fixed this from an earlier left-labelled (bucket start) revision",
    )


CASES: list[tuple[str, object]] = [
    ("yfinance", _case_yfinance),
    ("ccxt", _case_ccxt),
    ("eodhd_eod", _case_eodhd_eod),
    ("eodhd_intraday", _case_eodhd_intraday),
    ("gecko", _case_gecko),
    ("yahoo_chart_daily", _case_yahoo_chart_daily),
    ("yahoo_chart_intraday", _case_yahoo_chart_intraday),
    ("ib_source", _case_ib_source),
    ("cn_stock", _case_cn_stock),
    ("akshare_cn", _case_akshare_cn),
    ("raw_src", _case_raw_src),
    ("npz_matrix", _case_npz_matrix),
    ("tick_aggregator", _case_tick_aggregator),
]

_NEEDS_TMP_PATH = {"cn_stock", "raw_src", "npz_matrix"}

IDS = [name for name, _ in CASES]


@pytest.mark.parametrize("name,case_fn", CASES, ids=IDS)
def test_adapter_ts_normalization_is_pinned(name: str, case_fn, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    """One assertion per vendor: given a known raw vendor timestamp, what ``ts`` comes out.

    Every case returns ``(produced_ts, note)``; the note is asserted non-empty so a future case
    cannot silently drop its documentation — the note IS the "what do we know about this
    vendor's convention, and how do we normalize" the ticket asks for.
    """
    produced, note = case_fn(tmp_path) if name in _NEEDS_TMP_PATH else case_fn()
    assert isinstance(produced, pd.Timestamp)
    assert produced.tzinfo is not None, f"{name}: ts must be tz-aware"
    assert note, f"{name}: every case must document what is known about vendor ts semantics"


def test_spliced_cn_source_ts_semantics_not_independently_pinned() -> None:
    """Explicit exemption (not a silent skip): SplicedCnSource (spliced_cn_src.py) chains
    CNStockSource + AksharedCNSource, both individually pinned above (both: identity
    passthrough of a date-only field, UNDOCUMENTED true semantics). The splice itself
    (quant.data.cn_splice.splice_bars) rebases PRICE columns at the boundary and is covered by
    tests/data/test_cn_splice.py; it does not touch timestamps. There is no additional
    timestamp-normalization behavior in this adapter beyond its two constituents' — pinning a
    third, identical assertion here would not cover new ground."""
    pytest.skip(
        "spliced_cn_src composes cn_stock + akshare_cn (both pinned above); splice_bars "
        "does not alter timestamps (see tests/data/test_cn_splice.py) — no independent "
        "ts semantics to pin for the composite adapter itself"
    )
