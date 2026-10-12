"""One shared contract for every ``DataSource`` adapter in the repo (qs-e1nu.4).

``src/quant/data/base.py`` declares the bars contract in three lines of docstring — columns
``[ts, open, high, low, close, volume]``, tz-aware UTC, sorted ascending — and then enforces
none of it. Until this file, that contract was asserted by copy-paste: ~14 per-adapter test
modules each re-stating ``list(df.columns) == [...]`` for the one vendor they happened to
cover, with nothing asserting the *set* of adapters was complete. A new vendor could ship
without a single line of the contract being checked, and several existing ones diverge in ways
no per-adapter test was positioned to notice.

This file is the one place all of them are held to the same statement. The shape mirrors
``tests/data/test_bar_timestamp_convention.py`` (itself modelled on
``tests/strategy/test_strategy_contract.py``): an explicit :data:`SOURCES` registry of hermetic
per-adapter fixtures, parametrized with ``ids=``, plus :func:`test_every_datasource_subclass_is_
in_the_contract_registry`, which walks ``quant.data`` for :class:`DataSource` subclasses and
fails if one is missing here. Adding a vendor without adding a case is therefore a test failure,
not a silent hole. Zero network: every adapter is driven through its own injection seam (the
same seams its per-adapter test uses — ``fetch_fn=``/``hist_fn=``/``client=``, a patched
``requests.get``/``ccxt.<exchange>``, or a tmp_path fixture file).

**What a shared contract turned up.** The universal assertions below (column order, tz-aware
UTC, numeric OHLCV, an empty frame instead of a raise for a dataless symbol, a clean RangeIndex,
``supports()`` agreeing with ``supported_markets``) hold for all 14. Five further behaviors do
NOT. None is fixed here — this ticket is test-only, and inventing a fix inside a test file is
how a "contract" starts lying about the code — so each is pinned as it actually is, in an
explicit registry whose entries name the divergence and its cause. Every registry is asserted in
BOTH directions, so fixing a divergence *fails this file* and forces the registry to be updated
rather than the fix landing unnoticed:

* **the one outright failure, and the most serious thing here — FIXED in qs-e1nu.21:**
  ``spliced_cn`` (self-described as "THE single A-share bars seam") raised ``TypeError`` when
  either side carried a duplicate timestamp, and its two constituents were both in the
  pass-duplicates-through set below. ``cn_splice.splice_bars`` now deduplicates both sides
  before picking its rebase anchor. Full accounting, and why the fix went there rather than
  into a wider ``try/except`` at the call site, in
  :func:`test_spliced_cn_survives_a_duplicate_timestamp_on_either_side`.
* **FIXED in qs-e1nu.21:** ``npz_matrix`` returned the ``timestamps.npy`` axis in file order and
  never sorted, so a non-monotonic axis file yielded non-monotonic bars. A direct violation of
  base.py's "sorted ascending", safe in practice only because the axis is built monotonic
  upstream by a pipeline nothing here checks. It sorts now, and the registry is gone.
* **FIXED in qs-e1nu.21:** 6 of 14 adapters did not deduplicate ``ts`` (7 did, 1 crashed).
  Deduping was not stated in base.py, but was implemented by the majority and assumed
  downstream by anything that reindexes or joins on ``ts``. That ticket wrote the rule into
  base.py — including *which* copy wins — rather than picking a majority and calling it a
  standard, then brought the other 7 into line.
* **FIXED in qs-e1nu.21:** given an **integer** vendor volume, 9 of 14 returned ``int64`` and
  only 5 cast to ``float64``. An int64 column cannot hold NaN, so "no volume for this bar" had
  no representable value in the majority of adapters — the only available answer was ``0.0``,
  which already means a halted or untraded session.
* **FIXED in qs-e1nu.21:** 10 of 14 raised ``ValueError`` when handed a symbol from a market
  they do not declare; 4 returned an *empty frame*, which is indistinguishable from "this
  instrument has no data" and therefore turned a mis-routed symbol into a silent hole. All 14
  refuse now (``cn_stock`` / ``akshare_cn`` / ``spliced_cn`` / ``npz_matrix`` gained an explicit
  ``supports()`` guard) and the registry is gone.

A sixth divergence needed no registry because it was unanimous — every adapter's empty frame was
object-dtype. **FIXED in qs-e1nu.21** by a single seam (:func:`quant.data.base.empty_bars`) that
all 14 now call: see :func:`test_an_empty_result_keeps_its_columns_and_its_dtypes`.
"""

from __future__ import annotations

import importlib
import json
import pkgutil
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, Mock, patch

import httpx
import numpy as np
import pandas as pd
import pytest

from quant.core.symbols import Symbol
from quant.data.base import DataSource

COLS = ["ts", "open", "high", "low", "close", "volume"]

_START = datetime(2024, 1, 1, tzinfo=UTC)
_END = datetime(2024, 1, 31, tzinfo=UTC)

#: Deliberately out of order and free of duplicates: the base.py contract says "sorted
#: ascending", so every adapter is handed a vendor payload that is not, and must fix it.
#: Duplicates are exercised separately (see ``DUPLICATED_DATES``) because deduping — unlike
#: sorting — is not uniformly implemented and cannot be asserted for all adapters at once.
UNSORTED_DATES = ("2024-01-04", "2024-01-02", "2024-01-03")

#: Same window with the middle bar repeated, for the dedup registry.
DUPLICATED_DATES = ("2024-01-03", "2024-01-02", "2024-01-03")

#: Integer volumes throughout, so ``float64`` in the output means the adapter *cast* rather
#: than that the fixture happened to hand it floats.
_VOL = 1000


# ---------------------------------------------------------------------------
# Per-adapter hermetic fixtures.
#
# Each ``bars(dates, tmp_path)`` drives one adapter end-to-end through its own injection seam
# with one bar per date in ``dates`` — and with ``dates=()`` produces that adapter's natural
# "vendor has nothing for this symbol" answer, which is what the empty-frame assertions use.
# ---------------------------------------------------------------------------


def _ccxt(dates: Sequence[str], _tmp: Path) -> pd.DataFrame:
    from quant.data.sources.ccxt_src import CCXTSource

    rows = [[_ms(d), 1.0, 2.0, 0.5, 1.5, _VOL] for d in dates]
    with patch("ccxt.binance") as ex_cls:
        ex = MagicMock()
        # The adapter paginates until a batch comes back empty or the cursor stops advancing.
        ex.fetch_ohlcv.side_effect = [rows, []]
        ex_cls.return_value = ex
        return CCXTSource(exchange="binance").fetch_bars(
            Symbol.parse("crypto.spot.BTC/USDT"), _START, _END
        )


def _eodhd_eod(dates: Sequence[str], _tmp: Path) -> pd.DataFrame:
    from quant.data.sources.eodhd_eod_src import EODHDEODSource

    rows = [
        {"date": d, "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "volume": _VOL}
        for d in dates
    ]
    with patch("quant.data.sources.eodhd_eod_src.requests.get", return_value=_json_response(rows)):
        return EODHDEODSource(api_key="tok").fetch_bars(Symbol.parse("us.stock.AAPL"), _START, _END)


def _eodhd_intraday(dates: Sequence[str], _tmp: Path) -> pd.DataFrame:
    from quant.data.sources.eodhd_intraday_src import EODHDIntradaySource

    rows = [
        {
            "timestamp": int(pd.Timestamp(f"{d} 14:30", tz="UTC").timestamp()),
            "open": 1.0,
            "high": 2.0,
            "low": 0.5,
            "close": 1.5,
            "volume": _VOL,
        }
        for d in dates
    ]
    with patch(
        "quant.data.sources.eodhd_intraday_src.requests.get", return_value=_json_response(rows)
    ):
        # One chunk (1m chunks are 7 days) so this stays a single-response case; the
        # cross-chunk path gets its own test below.
        return EODHDIntradaySource(api_key="tok").fetch_bars(
            Symbol.parse("us.stock.AAPL"),
            datetime(2024, 1, 2, tzinfo=UTC),
            datetime(2024, 1, 5, tzinfo=UTC),
            timeframe="1m",
        )


def _gecko(dates: Sequence[str], _tmp: Path) -> pd.DataFrame:
    from quant.data.sources.gecko_src import GeckoTerminalSource

    payload = {
        "data": {
            "attributes": {"ohlcv_list": [[_secs(d), 1.0, 2.0, 0.5, 1.5, _VOL] for d in dates]}
        }
    }
    return GeckoTerminalSource(
        network="solana", pool_address="So1111", client=_mock_httpx(payload)
    ).fetch_bars(Symbol.parse("crypto.spot.SOL/USDC"), _START, _END)


def _yahoo_chart(dates: Sequence[str], _tmp: Path) -> pd.DataFrame:
    from quant.data.sources.yahoo_chart_src import YahooChartSource

    payload = (
        {"chart": {"result": None, "error": None}}
        if not dates
        else _yahoo_payload([_secs(f"{d} 14:30") for d in dates])
    )
    with patch(
        "quant.data.sources.yahoo_chart_src.requests.get", return_value=_json_response(payload)
    ):
        return YahooChartSource().fetch_bars(Symbol.parse("us.stock.AAPL"), _START, _END)


def _stockanalysis(dates: Sequence[str], _tmp: Path) -> pd.DataFrame:
    from quant.data.sources.stockanalysis_src import StockAnalysisSource

    # Vendor ships newest-first; ``dates`` arrives deliberately unsorted, so reversing it
    # keeps the fixture faithful without pre-sorting the payload for the adapter.
    rows = [
        {"t": d, "o": 1.0, "h": 2.0, "l": 0.5, "c": 1.5, "a": 1.5, "v": _VOL}
        for d in reversed(list(dates))
    ]
    payload = {"status": 200, "data": rows}
    with patch(
        "quant.data.sources.stockanalysis_src.requests.get", return_value=_json_response(payload)
    ):
        return StockAnalysisSource().fetch_bars(Symbol.parse("us.stock.AAPL"), _START, _END)


def _ib(dates: Sequence[str], _tmp: Path) -> pd.DataFrame:
    from quant.data.sources.ib_source import IBSource

    raw = [
        SimpleNamespace(
            ts_event=int(pd.Timestamp(d, tz="UTC").value),
            # ts_init is the close-time field the adapter reads (qs-3jxz).
            ts_init=int(pd.Timestamp(d, tz="UTC").value),
            open=1.0,
            high=2.0,
            low=0.5,
            close=1.5,
            volume=_VOL,
        )
        for d in dates
    ]
    src = IBSource(fetch_fn=lambda **_kw: raw, min_request_interval=0.0)
    return src.fetch_bars(Symbol.parse("us.stock.AAPL"), _START, _END)


def _cn_stock(dates: Sequence[str], tmp: Path) -> pd.DataFrame:
    from quant.data.sources.cn_stock_src import CNStockSource

    root = tmp / "cn"
    _write_jqdata_parquet(root, "000001", dates)
    return CNStockSource(root=root).fetch_bars(Symbol.parse("cn.stock.000001"), _START, _END)


def _cn_futures(dates: Sequence[str], tmp: Path) -> pd.DataFrame:
    from quant.data.sources.cn_futures_src import CNFuturesSource

    root = tmp / "fut"
    ddir = root / "cn_futures" / "daily"
    ddir.mkdir(parents=True, exist_ok=True)
    if dates:  # dates=() writes nothing: the honest "no such contract file" empty case
        n = len(dates)
        pd.DataFrame(
            {
                "date": pd.to_datetime(list(dates)),
                "open": [1.0] * n,
                "close": [1.5] * n,
                "high": [2.0] * n,
                "low": [0.5] * n,
                "volume": [_VOL] * n,
                "open_interest": [_VOL] * n,
            }
        ).to_parquet(ddir / "IC2401.CCFX.parquet")
    return CNFuturesSource(root=root).fetch_bars(
        Symbol.parse("cn.futures.IC2401.CCFX"), _START, _END
    )


def _akshare_cn(dates: Sequence[str], _tmp: Path) -> pd.DataFrame:
    from quant.data.sources.akshare_cn_src import AksharedCNSource

    return AksharedCNSource(hist_fn=_akshare_hist_fn(dates)).fetch_bars(
        Symbol.parse("cn.stock.000001"), _START, _END
    )


def _spliced_cn(dates: Sequence[str], tmp: Path) -> pd.DataFrame:
    """The real composite: a real ``CNStockSource`` (tmp parquet) + a real ``AksharedCNSource``
    (injected ``hist_fn``), not two stubs — the splice at the frozen boundary IS this adapter's
    behavior, so the shared contract has to run through it rather than around it.

    AkShare is given the jqdata dates **plus one day past the last of them**, on a deliberately
    different price level (15.0 vs 1.5, so the rebase ratio is 0.1 rather than an invisible 1.0).
    Both halves matter: the shared dates give ``splice_bars`` its rebase anchor, and the extra
    day is what makes ``tail = a[a.index > freeze]`` non-empty. Without it the tail is always
    empty and every assertion in this file would run over the jqdata half alone — i.e. over
    ``CNStockSource`` a second time, never over the rebased increment that is this adapter's
    entire reason to exist."""
    from quant.data.sources.akshare_cn_src import AksharedCNSource
    from quant.data.sources.cn_stock_src import CNStockSource
    from quant.data.sources.spliced_cn_src import SplicedCnSource

    root = tmp / "cn_spliced"
    _write_jqdata_parquet(root, "000001", dates)
    ak_dates = list(dates)
    if ak_dates:
        past_freeze = pd.Timestamp(max(ak_dates)) + pd.Timedelta(days=1)
        ak_dates.append(past_freeze.strftime("%Y-%m-%d"))
    src = SplicedCnSource(
        jq=CNStockSource(root=root),
        ak=AksharedCNSource(hist_fn=_akshare_hist_fn(ak_dates, close=15.0)),
    )
    return src.fetch_bars(Symbol.parse("cn.stock.000001"), _START, _END)


def _raw(dates: Sequence[str], tmp: Path) -> pd.DataFrame:
    from quant.data.sources.raw_src import RawSource

    root = tmp / "raw_root"
    d = root / "raw" / "eodhd" / "eod" / "US"
    d.mkdir(parents=True, exist_ok=True)
    n = len(dates)
    # The exchange dir must exist even for the empty case: an ABSENT dir means "off fornax"
    # and raises RawUnavailableError, which is a different thing from "no bars for this code"
    # (tests/data/test_source_raw.py pins both). Park a different code there for the empty case.
    code = "AAPL" if n else "MSFT"
    pd.DataFrame(
        {
            "date": list(dates) or ["2024-01-02"],
            "open": [1.0] * (n or 1),
            "high": [2.0] * (n or 1),
            "low": [0.5] * (n or 1),
            "close": [1.5] * (n or 1),
            "adjusted_close": [1.5] * (n or 1),
            "volume": [_VOL] * (n or 1),
        }
    ).to_parquet(d / f"{code}.parquet", index=False)
    return RawSource(raw_root=str(root)).fetch_bars(Symbol.parse("us.stock.AAPL"), _START, _END)


def _npz_matrix(dates: Sequence[str], tmp: Path) -> pd.DataFrame:
    from quant.data.sources.npz_matrix_src import NpzMatrixSource

    root = tmp / "npz"
    root.mkdir(parents=True, exist_ok=True)
    n = len(dates)
    (root / "pairs.txt").write_text("AAA\n")
    np.save(
        root / "timestamps.npy",
        np.array(list(dates) or ["2024-01-02"], dtype="datetime64[ns]"),
    )
    np.savez(root / "adjusted_close.npz", data=np.array([[1.5] * (n or 1)]))
    np.savez(root / "open.npz", data=np.array([[1.0] * (n or 1)]))
    np.savez(root / "high.npz", data=np.array([[2.0] * (n or 1)]))
    np.savez(root / "low.npz", data=np.array([[0.5] * (n or 1)]))
    np.savez(root / "volume.npz", data=np.array([[_VOL] * (n or 1)]))
    # Empty case = a code absent from pairs.txt (the matrix always has *some* date axis).
    code = "AAA" if n else "ZZZ"
    return NpzMatrixSource(root).fetch_bars(Symbol.parse(f"us.stock.{code}"), _START, _END)


def _openbb(dates: Sequence[str], _tmp: Path) -> pd.DataFrame:
    from quant.data.openbb.source import OpenBBSource

    n = len(dates)
    frame = pd.DataFrame(
        {
            "date": list(dates),
            "open": [1.0] * n,
            "high": [2.0] * n,
            "low": [0.5] * n,
            "close": [1.5] * n,
            "volume": [_VOL] * n,
        }
    )
    return OpenBBSource(fetch_fn=lambda **_kw: frame).fetch_bars(
        Symbol.parse("us.stock.AAPL"), _START, _END
    )


def _polymarket(dates: Sequence[str], _tmp: Path) -> pd.DataFrame:
    from quant.data.polymarket.source import PolymarketSource

    slug = "will-x-happen"
    meta = [{"slug": slug, "clobTokenIds": json.dumps(["tok_yes", "tok_no"]), "conditionId": "c"}]
    history = {"history": [{"t": _secs(d), "p": 0.4} for d in dates]}
    responses = (
        # Unknown slug: Gamma is queried TWICE (bare, then closed=true — resolved markets do
        # not match the bare query), so "no such market" costs two empty responses, not one.
        [_json_response([]), _json_response([])]
        if not dates
        else [_json_response(meta), _json_response(history)]
    )
    with patch("quant.data.polymarket.api.requests.get", side_effect=responses):
        return PolymarketSource().fetch_bars(
            Symbol.parse(f"polymarket.binary.{slug}"), _START, _END
        )


def _ib_fx(dates: Sequence[str], tmp: Path) -> pd.DataFrame:
    from quant.data.sources.ib_fx_source import IbForexSource

    d = tmp / "ibfx" / "raw" / "ib" / "forex" / "EURUSD" / "1d"
    d.mkdir(parents=True, exist_ok=True)
    n = len(dates)
    pd.DataFrame(
        {
            "open": [1.0] * (n or 1),
            "high": [1.2] * (n or 1),
            "low": [0.9] * (n or 1),
            "close": [1.1] * (n or 1),
            "volume": [_VOL] * (n or 1),
            "ts": pd.to_datetime(list(dates) or ["2024-01-02"], utc=True),
        }
    ).to_parquet(d / "MIDPOINT.parquet", index=False)
    # Empty case = a pair with no archive directory (GBPUSD), not an empty file.
    code = "EURUSD" if n else "GBPUSD"
    return IbForexSource(tmp / "ibfx").fetch_bars(Symbol.parse(f"fx.spot.{code}"), _START, _END)


# ---------------------------------------------------------------------------
# The registry.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Adapter:
    """One vendor adapter wired to a hermetic fixture.

    ``bars(dates, tmp_path)`` returns what the adapter produces for one bar per date, and for
    ``dates=()`` the adapter's own "nothing for this symbol" answer. ``make`` builds a bare
    instance for the ``supports()`` assertions; ``off_market`` is a symbol from a market this
    adapter does not declare.

    ``extra_rows`` is how many bars the fixture produces *beyond* one per requested date. It is
    non-zero for exactly one adapter: ``spliced_cn``'s fixture appends one AkShare day past the
    frozen boundary, because that day IS the adapter's reason to exist (without it the splice
    tail is empty and every assertion here would run over the jqdata half alone). Declared as a
    field rather than special-cased inside a test so the exception is visible in the registry."""

    id: str
    cls_path: str
    make: Callable[[Path], DataSource]
    bars: Callable[[Sequence[str], Path], pd.DataFrame]
    symbol: str
    off_market: str
    extra_rows: int = 0


SOURCES: list[Adapter] = [
    Adapter(
        id="ccxt",
        cls_path="quant.data.sources.ccxt_src.CCXTSource",
        make=lambda _t: _make_ccxt(),
        bars=_ccxt,
        symbol="crypto.spot.BTC/USDT",
        off_market="us.stock.AAPL",
    ),
    Adapter(
        id="eodhd_eod",
        cls_path="quant.data.sources.eodhd_eod_src.EODHDEODSource",
        make=lambda _t: _cls("quant.data.sources.eodhd_eod_src.EODHDEODSource")(api_key="tok"),
        bars=_eodhd_eod,
        symbol="us.stock.AAPL",
        off_market="cn.stock.000001",
    ),
    Adapter(
        id="eodhd_intraday",
        cls_path="quant.data.sources.eodhd_intraday_src.EODHDIntradaySource",
        make=lambda _t: _cls("quant.data.sources.eodhd_intraday_src.EODHDIntradaySource")(
            api_key="tok"
        ),
        bars=_eodhd_intraday,
        symbol="us.stock.AAPL",
        off_market="cn.stock.000001",
    ),
    Adapter(
        id="gecko",
        cls_path="quant.data.sources.gecko_src.GeckoTerminalSource",
        make=lambda _t: _cls("quant.data.sources.gecko_src.GeckoTerminalSource")(
            pool_address="So1111"
        ),
        bars=_gecko,
        symbol="crypto.spot.SOL/USDC",
        off_market="us.stock.AAPL",
    ),
    Adapter(
        id="yahoo_chart",
        cls_path="quant.data.sources.yahoo_chart_src.YahooChartSource",
        make=lambda _t: _cls("quant.data.sources.yahoo_chart_src.YahooChartSource")(),
        bars=_yahoo_chart,
        symbol="us.stock.AAPL",
        off_market="cn.stock.000001",
    ),
    Adapter(
        id="stockanalysis",
        cls_path="quant.data.sources.stockanalysis_src.StockAnalysisSource",
        make=lambda _t: _cls("quant.data.sources.stockanalysis_src.StockAnalysisSource")(),
        bars=_stockanalysis,
        symbol="us.stock.AAPL",
        off_market="cn.stock.000001",
    ),
    Adapter(
        id="ib",
        cls_path="quant.data.sources.ib_source.IBSource",
        make=lambda _t: _cls("quant.data.sources.ib_source.IBSource")(
            fetch_fn=lambda **_kw: [], min_request_interval=0.0
        ),
        bars=_ib,
        symbol="us.stock.AAPL",
        off_market="cn.stock.000001",
    ),
    Adapter(
        id="cn_stock",
        cls_path="quant.data.sources.cn_stock_src.CNStockSource",
        make=lambda t: _cls("quant.data.sources.cn_stock_src.CNStockSource")(root=t / "cn"),
        bars=_cn_stock,
        symbol="cn.stock.000001",
        off_market="us.stock.AAPL",
    ),
    Adapter(
        id="cn_futures",
        cls_path="quant.data.sources.cn_futures_src.CNFuturesSource",
        make=lambda t: _cls("quant.data.sources.cn_futures_src.CNFuturesSource")(root=t / "fut"),
        bars=_cn_futures,
        symbol="cn.futures.IC2401.CCFX",
        off_market="cn.stock.000001",
    ),
    Adapter(
        id="akshare_cn",
        cls_path="quant.data.sources.akshare_cn_src.AksharedCNSource",
        make=lambda _t: _cls("quant.data.sources.akshare_cn_src.AksharedCNSource")(
            hist_fn=_akshare_hist_fn(())
        ),
        bars=_akshare_cn,
        symbol="cn.stock.000001",
        off_market="us.stock.AAPL",
    ),
    Adapter(
        id="spliced_cn",
        cls_path="quant.data.sources.spliced_cn_src.SplicedCnSource",
        make=lambda t: _make_spliced(t),
        bars=_spliced_cn,
        symbol="cn.stock.000001",
        off_market="us.stock.AAPL",
        extra_rows=1,  # the AkShare day past the freeze — see Adapter.extra_rows and _spliced_cn
    ),
    Adapter(
        id="raw",
        cls_path="quant.data.sources.raw_src.RawSource",
        make=lambda t: _cls("quant.data.sources.raw_src.RawSource")(raw_root=str(t / "raw_root")),
        bars=_raw,
        symbol="us.stock.AAPL",
        off_market="cn.stock.000001",
    ),
    Adapter(
        id="ib_fx",
        cls_path="quant.data.sources.ib_fx_source.IbForexSource",
        make=lambda t: _cls("quant.data.sources.ib_fx_source.IbForexSource")(t),
        bars=_ib_fx,
        symbol="fx.spot.EURUSD",
        off_market="us.stock.AAPL",
    ),
    Adapter(
        id="npz_matrix",
        cls_path="quant.data.sources.npz_matrix_src.NpzMatrixSource",
        make=lambda t: _make_npz_bare(t),
        bars=_npz_matrix,
        symbol="us.stock.AAA",
        off_market="cn.stock.000001",
    ),
    Adapter(
        id="openbb",
        cls_path="quant.data.openbb.source.OpenBBSource",
        make=lambda _t: _cls("quant.data.openbb.source.OpenBBSource")(
            fetch_fn=lambda **_kw: pd.DataFrame()
        ),
        bars=_openbb,
        symbol="us.stock.AAPL",
        off_market="cn.stock.000001",
    ),
    Adapter(
        id="polymarket",
        cls_path="quant.data.polymarket.source.PolymarketSource",
        make=lambda _t: _cls("quant.data.polymarket.source.PolymarketSource")(),
        bars=_polymarket,
        symbol="polymarket.binary.will-x-happen",
        off_market="us.stock.AAPL",
    ),
]

IDS = [a.id for a in SOURCES]


# ---------------------------------------------------------------------------
# Divergence registries — see the module docstring. Each entry's value is WHY, and each
# registry is asserted in both directions, so fixing a divergence fails this file.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# The contract.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("adapter", SOURCES, ids=IDS)
def test_columns_are_the_canonical_six_in_order(adapter: Adapter, tmp_path: Path) -> None:
    """base.py: "columns: [ts, open, high, low, close, volume]". Order is load-bearing — the
    panel builders and ``bars_to_panels`` index positionally in places, and a reordered frame
    fails far from the adapter that produced it."""
    df = adapter.bars(UNSORTED_DATES, tmp_path)
    assert list(df.columns) == COLS


@pytest.mark.parametrize("adapter", SOURCES, ids=IDS)
def test_ts_is_tz_aware_utc(adapter: Adapter, tmp_path: Path) -> None:
    """base.py: "tz-aware UTC timestamps". A naive ts silently means "whatever the vendor's
    local exchange clock was", which is exactly the class of bug the FX data plane was built to
    stop (memory: two snapshot clocks mixed in one series)."""
    df = adapter.bars(UNSORTED_DATES, tmp_path)
    assert not df.empty, f"{adapter.id}: fixture produced no bars, nothing to assert"
    assert isinstance(df["ts"].dtype, pd.DatetimeTZDtype), f"{adapter.id}: ts is not datetime-tz"
    assert str(df["ts"].dt.tz) == "UTC"


@pytest.mark.parametrize("adapter", SOURCES, ids=IDS)
def test_ts_is_ascending_even_when_the_vendor_payload_is_not(
    adapter: Adapter, tmp_path: Path
) -> None:
    """base.py: "sorted ascending". Every adapter is fed an out-of-order payload here, so a
    passing adapter is one that actually sorts rather than one that got lucky.

    ``npz_matrix`` was the one exception (it emitted the ``timestamps.npy`` axis in file order,
    safe only because the fornax pipeline happens to write it monotonic) — fixed in qs-e1nu.21,
    so this now holds for all 14 with no registry."""
    df = adapter.bars(UNSORTED_DATES, tmp_path)
    assert df["ts"].is_monotonic_increasing, (
        f"{adapter.id} returned bars out of order: {df['ts'].tolist()}"
    )


@pytest.mark.parametrize("adapter", SOURCES, ids=IDS)
def test_duplicate_vendor_timestamps_are_deduplicated(adapter: Adapter, tmp_path: Path) -> None:
    """Was not stated in base.py when this file was written, merely implemented by 7 of 14
    adapters and *assumed* by every consumer that reindexes or joins on ``ts``. qs-e1nu.21 wrote
    it into the contract (``quant.data.base.DataSource``, which also fixes which copy wins) and
    brought the other 7 into line, so all 14 dedup and no registry is left. The third outcome —
    ``spliced_cn`` raising outright — has its own standing guard in
    :func:`test_spliced_cn_survives_a_duplicate_timestamp_on_either_side`."""
    df = adapter.bars(DUPLICATED_DATES, tmp_path)
    n_dupes = int(df["ts"].duplicated().sum())
    assert n_dupes == 0, f"{adapter.id} emitted duplicate ts: {df['ts'].tolist()}"
    assert len(df) == len(set(DUPLICATED_DATES)) + adapter.extra_rows


@pytest.mark.parametrize("adapter", SOURCES, ids=IDS)
def test_ohlcv_columns_are_numeric(adapter: Adapter, tmp_path: Path) -> None:
    """The universal dtype invariant. ``object``-dtype prices are the failure mode when a vendor
    ships numbers as JSON strings and the adapter forgets ``to_numeric`` — arithmetic then
    silently concatenates strings instead of raising."""
    df = adapter.bars(UNSORTED_DATES, tmp_path)
    for col in COLS[1:]:
        assert pd.api.types.is_numeric_dtype(df[col]), f"{adapter.id}: {col} is {df[col].dtype}"


@pytest.mark.parametrize("adapter", SOURCES, ids=IDS)
def test_volume_dtype(adapter: Adapter, tmp_path: Path) -> None:
    """Given an INTEGER vendor volume, does the adapter cast to float64 or pass int64 through?

    The fixtures all hand over ``int`` volumes precisely so "float64" here means the adapter
    cast, not that it was handed floats — which matters, because the ccxt/gecko fixtures a
    reader would write by hand carry float volumes and would hide the difference. That is the
    whole reason this test is not tautological, so do not "simplify" ``_VOL`` to a float.

    Only 5 of 14 came out float64 before qs-e1nu.21, and one of those did not really count:
    ``polymarket`` synthesizes ``volume = 0.0`` and never sees a vendor volume at all (its
    endpoint has none), so the genuine casts numbered **four** — ``eodhd_eod``, ``ib``, ``raw``
    and ``npz_matrix``. The other 9 passed the vendor's dtype through; an int64 column cannot
    hold NaN, so for those "this bar has no volume figure" had no representable value and the
    only available answer was ``0.0``, which already means a halted or untraded session. All 14
    cast now (contract: ``quant.data.base.DataSource``)."""
    df = adapter.bars(UNSORTED_DATES, tmp_path)
    assert df["volume"].dtype == np.float64, f"{adapter.id}: volume is {df['volume'].dtype}"


@pytest.mark.parametrize("adapter", SOURCES, ids=IDS)
def test_a_symbol_with_no_data_returns_an_empty_frame_rather_than_raising(
    adapter: Adapter, tmp_path: Path
) -> None:
    """ "No bars for this instrument" is an ordinary answer, not an error — a raise here would
    sink a whole cross-sectional panel over one delisted name. The frame must still carry the
    six columns so callers can concat/reindex it without special-casing."""
    df = adapter.bars((), tmp_path)
    assert df.empty
    assert list(df.columns) == COLS


@pytest.mark.parametrize("adapter", SOURCES, ids=IDS)
def test_an_empty_result_keeps_its_columns_and_its_dtypes(adapter: Adapter, tmp_path: Path) -> None:
    """Was the one divergence with no registry, because it was unanimous: EVERY adapter built its
    empty frame as ``pd.DataFrame(columns=[...])``, which is object-dtype throughout — the ``ts``
    column of an empty result was NOT the ``datetime64[ns, UTC]`` a populated one has.

    Two consequences, and the second is why it was worth fixing rather than documenting:

    * ``df["ts"].dt`` raises ``AttributeError`` on an object-dtype empty result, so any caller
      inspecting ``.dt.tz`` had to guard for emptiness first;
    * ``pd.concat([empty, populated])`` emits pandas 2's ``FutureWarning`` about empty entries
      and dtype determination, and is documented to change behavior in a future pandas — at
      which point a mixed concat starts yielding an object-dtype ``ts`` instead of a tz-aware
      one. That was a dated time-bomb under every fan-in that concatenates per-symbol frames,
      i.e. under every cross-sectional panel this repo builds.

    qs-e1nu.21 replaced all 14 hand-rolled constructions with the single
    :func:`quant.data.base.empty_bars` seam, so an empty result now carries the same dtypes a
    populated one does. Asserted per adapter (not once on the helper) because the point is that
    every adapter *goes through* the seam — a fifteenth writing ``pd.DataFrame(columns=...)``
    by hand fails here."""
    df = adapter.bars((), tmp_path)
    assert isinstance(df["ts"].dtype, pd.DatetimeTZDtype), (
        f"{adapter.id} returns an untyped empty frame ({df['ts'].dtype}) — build it with "
        "quant.data.base.empty_bars() rather than pd.DataFrame(columns=...)"
    )
    assert str(df["ts"].dt.tz) == "UTC", adapter.id
    for col in COLS[1:]:
        assert df[col].dtype == np.float64, f"{adapter.id}: empty {col} is {df[col].dtype}"


@pytest.mark.parametrize("adapter", SOURCES, ids=IDS)
def test_supports_agrees_with_the_declared_markets(adapter: Adapter, tmp_path: Path) -> None:
    """``supports()`` is pure membership in ``supported_markets`` (base.py:43), so the thing
    worth asserting is that each adapter's DECLARATION matches the market it actually serves —
    i.e. the symbol its own fixture drives it with is one it claims, and a foreign one is not."""
    src = adapter.make(tmp_path)
    mine, foreign = Symbol.parse(adapter.symbol), Symbol.parse(adapter.off_market)
    assert src.supported_markets, f"{adapter.id} declares no supported_markets"
    assert all(isinstance(m, str) for m in src.supported_markets)
    assert mine.market_full in src.supported_markets
    assert src.supports(mine) is True
    assert src.supports(foreign) is False, (
        f"{adapter.id} claims {foreign.market_full}, which its fixture treats as foreign"
    )


@pytest.mark.parametrize("adapter", SOURCES, ids=IDS)
def test_a_foreign_market_symbol_is_refused_not_silently_empty(
    adapter: Adapter, tmp_path: Path
) -> None:
    """A symbol from a market the adapter does not declare is a routing bug at the call site.
    Raising surfaces it; returning an empty frame makes it indistinguishable from a legitimately
    dataless instrument, and the caller books a hole. All 14 raise since qs-e1nu.21.

    Note that *how* they refuse still differs, and that is fine. ``eodhd_eod``, ``raw`` and
    ``ib`` never call ``supports()`` at all: their symbol-mapping helpers (``eodhd_code``,
    ``instrument_id_for_symbol``) raise for an unmapped market, which is the same refusal
    arriving one layer down. The four that used to return empty — ``cn_stock``, ``akshare_cn``,
    ``spliced_cn``, ``npz_matrix`` — are the ones that neither checked nor mapped: they are
    constructed against an explicit local store (a jqdata parquet dir, a pairs.txt matrix), so
    an unknown code is simply a missing file and a foreign market was indistinguishable from
    one. They now carry an explicit ``supports()`` guard."""
    src = adapter.make(tmp_path)
    foreign = Symbol.parse(adapter.off_market)
    with pytest.raises(ValueError):
        src.fetch_bars(foreign, _START, _END)


@pytest.mark.parametrize("adapter", SOURCES, ids=IDS)
def test_the_returned_index_is_a_clean_range(adapter: Adapter, tmp_path: Path) -> None:
    """A frame that was filtered/sorted but not ``reset_index``-ed carries the vendor's original
    positions, so ``df.iloc[i]`` and ``df.loc[i]`` disagree — the shape of bug that shows up as
    an off-by-one bar in a backtest rather than as an exception."""
    df = adapter.bars(UNSORTED_DATES, tmp_path)
    assert df.index.tolist() == list(range(len(df))), f"{adapter.id}: index is {df.index.tolist()}"


# ---------------------------------------------------------------------------
# Registry completeness — the guard that makes the list above load-bearing.
# ---------------------------------------------------------------------------


def test_every_datasource_subclass_is_in_the_contract_registry() -> None:
    """Walks ``quant.data`` for concrete :class:`DataSource` subclasses and requires each to
    have a case above. Without this, the contract is only as good as whoever remembered to add
    to it — a new vendor adapter would ship uncovered and nothing would say so.

    Discovery is by package walk rather than a directory listing, so an adapter placed outside
    ``data/sources/`` is caught too (``polymarket`` and ``openbb`` both already live elsewhere,
    which is exactly why a ``sources/*.py`` glob would have been the wrong guard)."""
    import quant.data

    discovered: dict[str, str] = {}
    for mod in pkgutil.walk_packages(quant.data.__path__, prefix="quant.data."):
        module = importlib.import_module(mod.name)
        for attr in vars(module).values():
            if (
                isinstance(attr, type)
                and issubclass(attr, DataSource)
                and attr is not DataSource
                and attr.__module__ == module.__name__
            ):
                discovered[f"{attr.__module__}.{attr.__name__}"] = attr.__name__

    registered = {a.cls_path for a in SOURCES}
    missing = sorted(set(discovered) - registered)
    stale = sorted(registered - set(discovered))
    assert not missing, (
        f"DataSource subclasses with no shared-contract case: {missing}. Add an Adapter entry "
        "to SOURCES with a hermetic fixture (no network) — a new vendor must enter the contract."
    )
    assert not stale, f"SOURCES names classes that no longer exist: {stale}"
    # A tripwire on the SIZE of the fleet, on top of the set comparison above: adding a 15th
    # adapter is a real event someone should notice, not a number that drifts quietly.
    assert len(SOURCES) == len(discovered) == 16, (
        f"the adapter fleet changed size: {len(SOURCES)} registry cases vs {len(discovered)} "
        "discovered subclasses. If the two lists above already agree, nothing is broken — a "
        "vendor was legitimately added or removed, and this literal just needs bumping."
    )


def test_adapter_ids_are_unique() -> None:
    """``ids=`` collisions make a failure report point at the wrong vendor."""
    assert len(IDS) == len(set(IDS))


def test_npz_matrix_declares_a_class_level_default_and_lets_instances_override() -> None:
    """``NpzMatrixSource`` is the one adapter that also sets ``supported_markets`` in ``__init__``
    (one instance serves one market dir). It used to set it ONLY there, leaving the class
    attribute as the inherited empty tuple — which silently broke class-level introspection: any
    "which adapters serve us.stock" scan over classes found nothing here, and would have had to
    construct one, needing a root path it has no way to know. qs-e1nu.21 added the class-level
    default (mirroring the constructor's own ``market_full`` default); the per-instance override
    is the shape of the adapter and stays."""
    from quant.data.sources.npz_matrix_src import NpzMatrixSource

    assert NpzMatrixSource.supported_markets == ("us.stock",)
    assert NpzMatrixSource("/nonexistent").supported_markets == ("us.stock",)
    assert NpzMatrixSource("/nonexistent", market_full="fx.spot").supported_markets == ("fx.spot",)


# ---------------------------------------------------------------------------
# Cross-page dedup: the adapters that really paginate, driven with a boundary overlap.
# ---------------------------------------------------------------------------


def test_ccxt_dedups_the_bar_repeated_across_a_page_boundary() -> None:
    """``CCXTSource`` walks ``fetch_ohlcv`` with a ``since`` cursor set to ``last_ts + 1``.
    Exchanges routinely re-send the boundary candle anyway (and the cursor is in vendor-native
    ms, so it cannot be made exclusive), which is why the final ``drop_duplicates`` is load-
    bearing rather than defensive. Two recorded pages sharing 2024-01-03: 3 bars, not 4."""
    from quant.data.sources.ccxt_src import CCXTSource

    page1 = [
        [_ms("2024-01-02"), 1.0, 2.0, 0.5, 1.5, 10],
        [_ms("2024-01-03"), 1.0, 2.0, 0.5, 1.5, 11],
    ]
    page2 = [
        [_ms("2024-01-03"), 1.0, 2.0, 0.5, 1.5, 11],
        [_ms("2024-01-04"), 1.0, 2.0, 0.5, 1.5, 12],
    ]
    with patch("ccxt.binance") as ex_cls:
        ex = MagicMock()
        ex.fetch_ohlcv.side_effect = [page1, page2, []]
        ex_cls.return_value = ex
        df = CCXTSource(exchange="binance").fetch_bars(
            Symbol.parse("crypto.spot.BTC/USDT"), _START, _END
        )

    assert ex.fetch_ohlcv.call_count >= 2, "fixture did not exercise the pagination loop"
    assert df["ts"].tolist() == [
        pd.Timestamp(d, tz="UTC") for d in ("2024-01-02", "2024-01-03", "2024-01-04")
    ]
    assert not df["ts"].duplicated().any()


def test_eodhd_intraday_dedups_the_bar_repeated_across_a_chunk_boundary() -> None:
    """``EODHDIntradaySource`` splits a long window into fixed-width chunks (7 days at 1m) and
    concatenates. Adjacent chunks share their boundary instant — ``from``/``to`` are inclusive
    unix seconds — so the same minute arrives twice. ``keep="last"`` means the later chunk's
    version wins; asserted on the *volume* so the test would catch a silent flip to ``first``."""
    from quant.data.sources.eodhd_intraday_src import EODHDIntradaySource

    def row(ts: str, vol: int) -> dict[str, Any]:
        return {
            "timestamp": int(pd.Timestamp(ts, tz="UTC").timestamp()),
            "open": 1.0,
            "high": 2.0,
            "low": 0.5,
            "close": 1.5,
            "volume": vol,
        }

    chunks = [
        [row("2024-01-02 14:30", 100), row("2024-01-02 14:31", 111)],
        [row("2024-01-02 14:31", 222), row("2024-01-02 14:32", 300)],  # 14:31 repeated
    ]
    calls: list[int] = []

    def fake_get(*_a: object, **_kw: object) -> Mock:
        i = len(calls)
        calls.append(i)
        return _json_response(chunks[i] if i < len(chunks) else [])

    with patch("quant.data.sources.eodhd_intraday_src.requests.get", side_effect=fake_get):
        df = EODHDIntradaySource(api_key="tok").fetch_bars(
            Symbol.parse("us.stock.AAPL"),
            datetime(2024, 1, 1, tzinfo=UTC),
            datetime(2024, 1, 20, tzinfo=UTC),  # > 7 days -> multiple chunks
            timeframe="1m",
        )

    assert len(calls) >= 2, "fixture did not exercise the chunk loop"
    assert not df["ts"].duplicated().any()
    assert len(df) == 3
    # ts is shifted +1 bar width (open -> close, qs-3jxz), so 14:31 lands at 14:32.
    kept = df.loc[df["ts"] == pd.Timestamp("2024-01-02 14:32", tz="UTC"), "volume"]
    assert kept.tolist() == [222], "keep='last' — the later chunk's revision must win"


def test_gecko_dedups_repeated_rows_within_one_response() -> None:
    """GeckoTerminal answers with a single capped ``ohlcv_list`` rather than pages, so its
    duplicate risk is intra-response (the pool endpoint repeats a bucket when a pool is thin).
    ``drop_duplicates("ts")`` after the window filter is what covers it."""
    from quant.data.sources.gecko_src import GeckoTerminalSource

    payload = {
        "data": {
            "attributes": {
                "ohlcv_list": [
                    [_secs("2024-01-03"), 1.0, 2.0, 0.5, 1.5, 11],
                    [_secs("2024-01-03"), 1.0, 2.0, 0.5, 1.5, 11],
                    [_secs("2024-01-02"), 1.0, 2.0, 0.5, 1.5, 10],
                ]
            }
        }
    }
    df = GeckoTerminalSource(pool_address="So1111", client=_mock_httpx(payload)).fetch_bars(
        Symbol.parse("crypto.spot.SOL/USDC"), _START, _END
    )
    assert df["ts"].tolist() == [
        pd.Timestamp("2024-01-02", tz="UTC"),
        pd.Timestamp("2024-01-03", tz="UTC"),
    ]


def test_yahoo_chart_dedups_the_duplicate_its_own_daily_normalization_creates() -> None:
    """``yahoo_chart`` is the only adapter that can MANUFACTURE a duplicate that was not in the
    vendor payload, which is why it keeps a case of its own: ``_parse`` emits two v8 bars
    stamped at different times on the same date (what a split/dividend event row or a repeated
    request across the day boundary produces), and the 1d/1w path then floors every ts with
    ``.dt.normalize()``, collapsing them onto one date key.

    **Where the fix had to go was load-bearing and not where it looked**, and this case is kept
    to hold it there: a ``drop_duplicates`` next to the existing ``sort_values`` inside
    ``_parse`` does NOT close this. At that point the two bars still hold their distinct v8
    timestamps (14:30 and 20:00) and a dedup removes zero rows — the duplicate is manufactured
    *downstream* of ``_parse``, by the ``.dt.normalize()`` in ``fetch_bars``. The fix (qs-e1nu.21)
    is a ``drop_duplicates`` **after that normalize()**. A ``_parse``-level one would leave this
    file's shared :func:`test_duplicate_vendor_timestamps_are_deduplicated` case red while
    looking like it had done something."""
    from quant.data.sources.yahoo_chart_src import YahooChartSource

    # Two distinct v8 timestamps, same UTC calendar date.
    payload = _yahoo_payload([_secs("2024-01-02 14:30"), _secs("2024-01-02 20:00")])
    with patch(
        "quant.data.sources.yahoo_chart_src.requests.get", return_value=_json_response(payload)
    ):
        daily = YahooChartSource().fetch_bars(Symbol.parse("us.stock.AAPL"), _START, _END)
        intraday = YahooChartSource().fetch_bars(
            Symbol.parse("us.stock.AAPL"), _START, _END, timeframe="1h"
        )

    assert len(daily) == 1, f"yahoo_chart kept {len(daily)} rows for one trading date"
    assert daily["ts"].tolist() == [pd.Timestamp("2024-01-02", tz="UTC")]
    # The other half of the contract: only the 1d/1w path floors, so the SAME payload at an
    # intraday timeframe keeps both bars. A dedup written above the normalize() — or one keyed
    # on the date rather than on ts — would silently eat one of these.
    assert len(intraday) == 2, "intraday bars keep their distinct v8 timestamps"


def test_spliced_cn_survives_a_duplicate_timestamp_on_either_side() -> None:
    """The sharpest thing the shared contract turned up, and now the standing guard on its fix
    (qs-e1nu.21). Kept on its own because it was a failure rather than a divergence.

    ``SplicedCnSource`` is described by its own module docstring as "THE single A-share bars
    seam" — every CN consumer reads through it. It composes two adapters and hands them to
    ``cn_splice.splice_bars``, which rebases on the latest common date with::

        ratio = float(j.loc[anchor, "close"]) / float(a.loc[anchor, "close"])

    A duplicated anchor date used to make ``.loc`` return a Series, and ``float()`` on a Series
    raises ``TypeError: cannot convert the series to <class 'float'>``. It was reachable rather
    than theoretical for two reasons, both since closed: neither constituent adapter dedup'd
    (they do now — the ``PASSES_DUPLICATE_TS_THROUGH`` registry above was deleted), and the
    ``splice_bars`` call sits OUTSIDE ``fetch_bars``'s ``try/except Exception: return hist``, so
    the TypeError propagated to the caller instead of degrading the way the seam's other failure
    modes do.

    **The call site is still outside that guard, deliberately.** Degrading here would silently
    drop the fresh AkShare increment — the CN paper track's out-of-sample clock would stop
    ticking with nothing raised — and would also swallow ``SpliceError`` (no rebase overlap),
    which is a separate question this ticket does not settle: a duplicate ts is a data *shape*
    the splice can fix and must not hide, whereas a missing overlap is a data *condition* it
    cannot (review #653 reached it with nothing worse than a name suspended across the whole
    overlap window). Whether the seam should degrade on that — an explicit ``except
    SpliceError``, never a blanket one — is its own ticket. The fix went into ``splice_bars``,
    which
    deduplicates both sides (last copy wins, like the neighbouring ``splice_guidance`` always
    did for its key). This test therefore asserts *the increment still arrives*, not merely that
    nothing raised — a degrade-to-history "fix" has to fail here."""
    from quant.data.cn_splice import splice_bars

    def bars(dates: list[str], *, close: float = 1.5) -> pd.DataFrame:
        n = len(dates)
        return pd.DataFrame(
            {
                "ts": pd.to_datetime(dates, utc=True),
                "open": [1.0] * n,
                "high": [2.0] * n,
                "low": [0.5] * n,
                "close": [close] * n,
                "volume": [_VOL] * n,
            }
        )

    dup = ["2024-01-02", "2024-01-03", "2024-01-03"]
    tail = [*dup, "2024-01-04"]
    for case, jq, ak in (
        ("both sides duplicated", bars(dup), bars(tail, close=15.0)),
        ("increment side only", bars(["2024-01-02", "2024-01-03"]), bars(tail, close=15.0)),
        ("history side only", bars(dup), bars(["2024-01-03", "2024-01-04"], close=15.0)),
    ):
        out = splice_bars(jq, ak)
        assert not out["ts"].duplicated().any(), f"{case}: {out['ts'].tolist()}"
        assert out["ts"].is_monotonic_increasing, case
        # the post-freeze increment survived — the half of the fix that a degrade would lose
        assert out["ts"].max() == pd.Timestamp("2024-01-04", tz="UTC"), case


# ---------------------------------------------------------------------------
# Fixture helpers.
# ---------------------------------------------------------------------------


def _cls(path: str) -> Any:
    module, _, name = path.rpartition(".")
    return getattr(importlib.import_module(module), name)


def _ms(ts: str) -> int:
    return int(pd.Timestamp(ts, tz="UTC").value // 1_000_000)


def _secs(ts: str) -> int:
    return int(pd.Timestamp(ts, tz="UTC").timestamp())


def _json_response(payload: object) -> Mock:
    resp = Mock(status_code=200)
    resp.json.return_value = payload
    resp.raise_for_status.return_value = None
    return resp


def _mock_httpx(payload: object) -> httpx.Client:
    return httpx.Client(
        transport=httpx.MockTransport(lambda _req: httpx.Response(200, json=payload))
    )


def _yahoo_payload(timestamps: list[int]) -> dict[str, Any]:
    n = len(timestamps)
    return {
        "chart": {
            "result": [
                {
                    "meta": {"symbol": "AAPL"},
                    "timestamp": timestamps,
                    "indicators": {
                        "quote": [
                            {
                                "open": [1.0] * n,
                                "high": [2.0] * n,
                                "low": [0.5] * n,
                                "close": [1.5] * n,
                                "volume": [_VOL] * n,
                            }
                        ]
                    },
                }
            ],
            "error": None,
        }
    }


def _write_jqdata_parquet(root: Path, code: str, dates: Sequence[str]) -> None:
    """A minimal jqdata-schema parquet (``<root>/daily/price/<code>.parquet``).

    ``dates=()`` writes nothing, so ``_resolve`` finds no file — the adapter's own "unknown
    code" path, and the honest empty case (an empty parquet would instead exercise pandas'
    empty-frame handling, which is not what a missing instrument looks like on fornax)."""
    if not dates:
        (root / "daily" / "price").mkdir(parents=True, exist_ok=True)
        return
    pdir = root / "daily" / "price"
    pdir.mkdir(parents=True, exist_ok=True)
    n = len(dates)
    pd.DataFrame(
        {
            "date": pd.to_datetime(list(dates)),
            "open": [1.0] * n,
            "high": [2.0] * n,
            "low": [0.5] * n,
            "close": [1.5] * n,
            "volume": [_VOL] * n,
            "factor": [1.0] * n,
            "paused": [0.0] * n,
        }
    ).to_parquet(pdir / f"{code}.parquet")


def _akshare_hist_fn(dates: Sequence[str], *, close: float = 1.5) -> Callable[..., pd.DataFrame]:
    """AkShare's ``stock_zh_a_hist`` shape (Chinese column names, hfq basis).

    ``close`` is a knob for the splice fixture only: hfq sits on a different adjustment base
    than jqdata, so handing the two vendors the same level would make ``splice_bars``'s rebase
    ratio 1.0 and hide whether it ran at all."""

    def hist_fn(
        symbol: str, period: str, start_date: str, end_date: str, adjust: str
    ) -> pd.DataFrame:
        n = len(dates)
        if not n:
            return pd.DataFrame()
        return pd.DataFrame(
            {
                "日期": list(dates),
                "股票代码": [symbol] * n,
                "开盘": [1.0] * n,
                "收盘": [close] * n,
                "最高": [2.0] * n,
                "最低": [0.5] * n,
                "成交量": [_VOL] * n,
                "成交额": [1e7] * n,
            }
        )

    return hist_fn


def _make_ccxt() -> DataSource:
    """``CCXTSource.__init__`` instantiates the exchange class, so even a bare instance needs
    ``ccxt.binance`` patched — the constructor is a network-capable seam, not a plain dataclass."""
    from quant.data.sources.ccxt_src import CCXTSource

    with patch("ccxt.binance") as ex_cls:
        ex = MagicMock()
        ex.fetch_ohlcv.return_value = []
        ex_cls.return_value = ex
        return CCXTSource(exchange="binance")


def _make_npz_bare(tmp: Path) -> DataSource:
    """``NpzMatrixSource`` reads ``pairs.txt`` lazily, so even a "bare" instance needs the file
    to exist — without it a foreign-market lookup dies on FileNotFoundError instead of taking
    the adapter's own "code not in this matrix" path."""
    from quant.data.sources.npz_matrix_src import NpzMatrixSource

    root = tmp / "npz_bare"
    root.mkdir(parents=True, exist_ok=True)
    (root / "pairs.txt").write_text("AAA\n")
    np.save(root / "timestamps.npy", np.array(["2024-01-02"], dtype="datetime64[ns]"))
    np.savez(root / "adjusted_close.npz", data=np.array([[1.5]]))
    return NpzMatrixSource(root)


def _make_spliced(tmp: Path) -> DataSource:
    from quant.data.sources.akshare_cn_src import AksharedCNSource
    from quant.data.sources.cn_stock_src import CNStockSource
    from quant.data.sources.spliced_cn_src import SplicedCnSource

    root = tmp / "cn_spliced_bare"
    (root / "daily" / "price").mkdir(parents=True, exist_ok=True)
    return SplicedCnSource(
        jq=CNStockSource(root=root), ak=AksharedCNSource(hist_fn=_akshare_hist_fn(()))
    )
