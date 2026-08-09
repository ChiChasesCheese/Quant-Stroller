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
``requests.get``/``ccxt.<exchange>``/``yfinance.download``, or a tmp_path fixture file).

**What a shared contract turned up.** The universal assertions below (column order, tz-aware
UTC, numeric OHLCV, an empty frame instead of a raise for a dataless symbol, a clean RangeIndex,
``supports()`` agreeing with ``supported_markets``) hold for all 14. Five further behaviors do
NOT. None is fixed here — this ticket is test-only, and inventing a fix inside a test file is
how a "contract" starts lying about the code — so each is pinned as it actually is, in an
explicit registry whose entries name the divergence and its cause. Every registry is asserted in
BOTH directions, so fixing a divergence *fails this file* and forces the registry to be updated
rather than the fix landing unnoticed:

* :data:`CRASHES_ON_DUPLICATE_TS` — the one outright failure, and the most serious thing here:
  ``spliced_cn`` (self-described as "THE single A-share bars seam") raises ``TypeError`` when
  either side carries a duplicate timestamp, and its two constituents are both in the
  pass-duplicates-through set below. Full accounting in
  :func:`test_spliced_cn_crashes_when_either_side_has_a_duplicate_timestamp`.
* :data:`DOES_NOT_SORT` — ``npz_matrix`` returns the ``timestamps.npy`` axis in file order and
  never sorts, so a non-monotonic axis file yields non-monotonic bars. A direct violation of
  base.py's "sorted ascending", safe in practice only because the axis is built monotonic
  upstream by a pipeline nothing here checks.
* :data:`PASSES_DUPLICATE_TS_THROUGH` — 6 of 14 adapters do not deduplicate ``ts`` (7 do, 1
  crashes). Deduping is not stated in base.py, but is implemented by the majority and assumed
  downstream by anything that reindexes or joins on ``ts``.
* :data:`VOLUME_PASSES_VENDOR_DTYPE_THROUGH` — given an **integer** vendor volume, 9 of 14
  return ``int64`` and only 5 cast to ``float64``. An int64 column cannot hold NaN, so "no
  volume for this bar" has no representable value in the majority of adapters.
* :data:`RETURNS_EMPTY_FOR_FOREIGN_MARKET` — 10 of 14 raise ``ValueError`` when handed a symbol
  from a market they do not declare; 4 return an *empty frame*, which is indistinguishable from
  "this instrument has no data" and therefore turns a mis-routed symbol into a silent hole.

A sixth divergence needs no registry because it is unanimous — every adapter's empty frame is
object-dtype: see :func:`test_an_empty_result_keeps_its_columns_but_loses_its_dtypes`.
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


def _yfinance(dates: Sequence[str], _tmp: Path) -> pd.DataFrame:
    from quant.data.sources.yfinance_src import YFinanceSource

    n = len(dates)
    payload = (
        pd.DataFrame()
        if not n
        else pd.DataFrame(
            {
                "Open": [1.0] * n,
                "High": [2.0] * n,
                "Low": [0.5] * n,
                "Close": [1.5] * n,
                "Volume": [_VOL] * n,
            },
            index=pd.DatetimeIndex(pd.to_datetime(list(dates)), name="Date"),
        )
    )
    with patch("yfinance.download", return_value=payload):
        return YFinanceSource().fetch_bars(Symbol.parse("us.stock.AAPL"), _START, _END)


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


# ---------------------------------------------------------------------------
# The registry.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Adapter:
    """One vendor adapter wired to a hermetic fixture.

    ``bars(dates, tmp_path)`` returns what the adapter produces for one bar per date, and for
    ``dates=()`` the adapter's own "nothing for this symbol" answer. ``make`` builds a bare
    instance for the ``supports()`` assertions; ``off_market`` is a symbol from a market this
    adapter does not declare."""

    id: str
    cls_path: str
    make: Callable[[Path], DataSource]
    bars: Callable[[Sequence[str], Path], pd.DataFrame]
    symbol: str
    off_market: str


SOURCES: list[Adapter] = [
    Adapter(
        id="yfinance",
        cls_path="quant.data.sources.yfinance_src.YFinanceSource",
        make=lambda _t: _cls("quant.data.sources.yfinance_src.YFinanceSource")(),
        bars=_yfinance,
        symbol="us.stock.AAPL",
        off_market="cn.stock.000001",
    ),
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

DOES_NOT_SORT: dict[str, str] = {
    "npz_matrix": (
        "returns the timestamps.npy axis in file order (fetch_bars never sorts) — the only "
        "adapter that can hand back non-monotonic ts, and a direct violation of base.py's "
        "'sorted ascending'. Safe today only because the fornax pipeline writes the axis "
        "monotonic; nothing in this repo checks that it did."
    ),
}

PASSES_DUPLICATE_TS_THROUGH: dict[str, str] = {
    "yfinance": "sort_values('ts') with no drop_duplicates",
    "yahoo_chart": (
        "_parse sorts but never dedups, and the 1d/1w path then calls .dt.normalize(), which "
        "can CREATE duplicates by flooring two same-day bars onto one date key"
    ),
    "ib": "sort_values('ts') with no drop_duplicates; IB re-sends bars across padded windows",
    "cn_stock": "sorts the parquet by date, no dedup",
    "akshare_cn": "sorts, no dedup",
    "npz_matrix": "one row per date-axis entry, emitted verbatim",
}

VOLUME_PASSES_VENDOR_DTYPE_THROUGH: dict[str, str] = {
    "yfinance": "yf.download column passed through unchanged",
    "ccxt": "the OHLCV row is loaded into the frame as-is; an int-volume exchange stays int64",
    "eodhd_intraday": "pd.to_numeric(volume) keeps int64 for an integer vendor field",
    "gecko": "ohlcv_list loaded as-is, same as ccxt",
    "yahoo_chart": "quote['volume'] list passed straight into the frame",
    "cn_stock": "df['volume'] passed through from the parquet",
    "akshare_cn": "pd.to_numeric on the 成交量 column keeps its dtype",
    "spliced_cn": "volume is carried through splice_bars unscaled, so it inherits cn_stock's",
    "openbb": "to_bars passes the provider's volume dtype through",
}

#: Worse than a divergence: a duplicate ``ts`` makes this adapter RAISE. See
#: :func:`test_spliced_cn_crashes_when_either_side_has_a_duplicate_timestamp`.
CRASHES_ON_DUPLICATE_TS: dict[str, str] = {
    "spliced_cn": (
        "cn_splice.splice_bars does float(j.loc[anchor, 'close']) — with a duplicated anchor "
        "date that .loc returns a Series and float() raises TypeError"
    ),
}

RETURNS_EMPTY_FOR_FOREIGN_MARKET: dict[str, str] = {
    "cn_stock": "no supports() check — looks for <code>.parquet and finds nothing",
    "akshare_cn": "no supports() check — the vendor call returns nothing for a US ticker",
    "spliced_cn": "inherits cn_stock/akshare_cn's silence",
    "npz_matrix": "no supports() check — the code is simply absent from pairs.txt",
}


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

    ``npz_matrix`` does not — see :data:`DOES_NOT_SORT`. The assertion is inverted rather than
    skipped so that fixing it fails here and forces the registry entry to go."""
    df = adapter.bars(UNSORTED_DATES, tmp_path)
    if adapter.id in DOES_NOT_SORT:
        assert not df["ts"].is_monotonic_increasing, (
            f"{adapter.id} now sorts its output — remove it from DOES_NOT_SORT "
            f"(current reason: {DOES_NOT_SORT[adapter.id]})"
        )
        return
    assert df["ts"].is_monotonic_increasing, (
        f"{adapter.id} returned bars out of order: {df['ts'].tolist()}"
    )


@pytest.mark.parametrize("adapter", SOURCES, ids=IDS)
def test_duplicate_vendor_timestamps_are_deduplicated(adapter: Adapter, tmp_path: Path) -> None:
    """Not stated in base.py, but implemented by 7 of 14 adapters and assumed by every consumer
    that reindexes or joins on ``ts``. Three outcomes exist across the fleet and all three are
    registered rather than skipped: dedup (the default asserted here), pass-through
    (:data:`PASSES_DUPLICATE_TS_THROUGH`) and outright failure
    (:data:`CRASHES_ON_DUPLICATE_TS`) — each asserted in its own direction so the registries
    cannot silently go stale."""
    if adapter.id in CRASHES_ON_DUPLICATE_TS:
        try:
            adapter.bars(DUPLICATED_DATES, tmp_path)
        except TypeError:
            return
        pytest.fail(
            f"{adapter.id} no longer raises on a duplicate ts — if it was fixed, remove it from "
            f"CRASHES_ON_DUPLICATE_TS and move it to the dedup or pass-through set as "
            f"appropriate (reason on file: {CRASHES_ON_DUPLICATE_TS[adapter.id]})"
        )
    df = adapter.bars(DUPLICATED_DATES, tmp_path)
    n_dupes = int(df["ts"].duplicated().sum())
    if adapter.id in PASSES_DUPLICATE_TS_THROUGH:
        assert n_dupes == 1, (
            f"{adapter.id} now dedups (or its fixture stopped producing a duplicate) — remove "
            f"it from PASSES_DUPLICATE_TS_THROUGH (reason on file: "
            f"{PASSES_DUPLICATE_TS_THROUGH[adapter.id]})"
        )
        return
    assert n_dupes == 0, f"{adapter.id} emitted duplicate ts: {df['ts'].tolist()}"
    assert len(df) == len(set(DUPLICATED_DATES))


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
    reader would write by hand carry float volumes and would hide the difference.

    Only 5 of 14 come out float64, and one of those does not really count: ``polymarket``
    synthesizes ``volume = 0.0`` and never sees a vendor volume at all (its endpoint has none),
    so the genuine casts number **four** — ``eodhd_eod`` (``.astype("float64")``), ``ib``
    (``float(b.volume)``), ``raw`` and ``npz_matrix``. The 9 in
    :data:`VOLUME_PASSES_VENDOR_DTYPE_THROUGH` pass the vendor's dtype through, and an int64
    column cannot hold NaN, so for those "this bar has no volume" has no representable value."""
    df = adapter.bars(UNSORTED_DATES, tmp_path)
    if adapter.id in VOLUME_PASSES_VENDOR_DTYPE_THROUGH:
        assert df["volume"].dtype == np.int64, (
            f"{adapter.id} volume is now {df['volume'].dtype} — if it casts to float64 now, "
            f"remove it from VOLUME_PASSES_VENDOR_DTYPE_THROUGH (reason on file: "
            f"{VOLUME_PASSES_VENDOR_DTYPE_THROUGH[adapter.id]})"
        )
        return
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
def test_an_empty_result_keeps_its_columns_but_loses_its_dtypes(
    adapter: Adapter, tmp_path: Path
) -> None:
    """The one divergence with no registry, because it is unanimous: EVERY adapter builds its
    empty frame as ``pd.DataFrame(columns=[...])``, which is object-dtype throughout — the
    ``ts`` column of an empty result is NOT the ``datetime64[ns, UTC]`` a populated one has.

    Two consequences, pinned here so the cost is on the record rather than discovered downstream:

    * ``df["ts"].dt`` raises ``AttributeError`` on an empty result, so any caller that inspects
      ``.dt.tz`` must guard for emptiness first (this file does, above);
    * ``pd.concat([empty, populated])`` emits pandas 2's ``FutureWarning`` about empty entries
      and dtype determination, and is documented to change behavior in a future pandas — at
      which point a mixed concat starts yielding an object-dtype ``ts`` instead of a tz-aware
      one. That is a dated time-bomb in every fan-in that concatenates per-symbol frames.

    Asserted (not merely noted) so that an adapter typing its empty frame properly shows up here
    as the deliberate change it would be."""
    df = adapter.bars((), tmp_path)
    assert df["ts"].dtype == object, (
        f"{adapter.id} now returns a typed empty frame ({df['ts'].dtype}) — that is an "
        "improvement; update this test to a per-adapter registry rather than deleting it."
    )
    with pytest.raises(AttributeError):
        _ = df["ts"].dt.tz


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
    dataless instrument, and the caller books a hole. 10 adapters raise; the 4 in
    :data:`RETURNS_EMPTY_FOR_FOREIGN_MARKET` do not.

    Skipping the ``supports()`` call is not what separates the two groups — ``eodhd_eod``,
    ``raw`` and ``ib`` never call it either, but still refuse, because their symbol-mapping
    helpers (``eodhd_code``, ``instrument_id_for_symbol``) raise for an unmapped market. The
    four here are the ones that neither check nor map: they are constructed against an explicit
    local store (a jqdata parquet dir, a pairs.txt matrix), so an unknown code is simply a
    missing file, and a foreign market is indistinguishable from one."""
    src = adapter.make(tmp_path)
    foreign = Symbol.parse(adapter.off_market)
    if adapter.id in RETURNS_EMPTY_FOR_FOREIGN_MARKET:
        # Caught rather than left to propagate: the whole point of this branch is to say what
        # to do when the adapter starts refusing, and a bare ValueError escaping here would
        # fail with the adapter's message instead of that instruction.
        try:
            out = src.fetch_bars(foreign, _START, _END)
        except ValueError as exc:
            pytest.fail(
                f"{adapter.id} now RAISES for a foreign market ({exc}) — that is the desired "
                f"behavior; remove it from RETURNS_EMPTY_FOR_FOREIGN_MARKET (reason on file: "
                f"{RETURNS_EMPTY_FOR_FOREIGN_MARKET[adapter.id]})"
            )
        assert out.empty, f"{adapter.id} returned rows for a symbol from {foreign.market_full}"
        return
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
    assert len(SOURCES) == len(discovered) == 14, (
        f"the adapter fleet changed size: {len(SOURCES)} registry cases vs {len(discovered)} "
        "discovered subclasses. If the two lists above already agree, nothing is broken — a "
        "vendor was legitimately added or removed, and this literal just needs bumping."
    )


def test_adapter_ids_are_unique() -> None:
    """``ids=`` collisions make a failure report point at the wrong vendor."""
    assert len(IDS) == len(set(IDS))


def test_npz_matrix_declares_its_market_only_on_the_instance() -> None:
    """``NpzMatrixSource`` is the one adapter whose ``supported_markets`` is set in ``__init__``
    (one instance serves one market dir) rather than on the class, so the CLASS attribute is the
    inherited empty tuple. Pinned because it silently breaks class-level introspection: any
    "which adapters serve us.stock" scan over classes finds nothing here, and would have to
    construct one — which needs a root path it has no way to know."""
    from quant.data.sources.npz_matrix_src import NpzMatrixSource

    assert NpzMatrixSource.supported_markets == ()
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


def test_yahoo_chart_does_not_dedup_and_daily_normalization_can_create_duplicates() -> None:
    """The gap named in :data:`PASSES_DUPLICATE_TS_THROUGH`, pinned concretely because
    ``yahoo_chart`` is the only adapter that can MANUFACTURE a duplicate that was not in the
    vendor payload: ``_parse`` never dedups, and the 1d/1w path then floors every ts with
    ``.dt.normalize()``. Two v8 bars stamped at different times on the same date — which is what
    a split/dividend event row or a repeated request across the day boundary produces — collapse
    onto one date key and are both kept.

    These assertions are the CURRENT behavior, not the desired one. **Where the fix has to go is
    load-bearing and not where it looks:** a ``drop_duplicates`` added next to the existing
    ``sort_values`` inside ``_parse`` does NOT close this. At that point the two bars still hold
    their distinct v8 timestamps (14:30 and 20:00) and a dedup removes zero rows — the duplicate
    is manufactured *downstream* of ``_parse``, by the ``.dt.normalize()`` in ``fetch_bars``. The
    fix is a ``drop_duplicates`` **after that normalize()**, and a ``_parse``-level one would
    leave this pin green while the shared
    :func:`test_duplicate_vendor_timestamps_are_deduplicated` case stayed red — two tests
    contradicting each other, with this docstring pointing at the wrong line."""
    from quant.data.sources.yahoo_chart_src import YahooChartSource

    # Two distinct v8 timestamps, same UTC calendar date.
    payload = _yahoo_payload([_secs("2024-01-02 14:30"), _secs("2024-01-02 20:00")])
    with patch(
        "quant.data.sources.yahoo_chart_src.requests.get", return_value=_json_response(payload)
    ):
        daily = YahooChartSource().fetch_bars(Symbol.parse("us.stock.AAPL"), _START, _END)

    # Ordered so the assertion carrying the pointer fires FIRST once the adapter is fixed —
    # a bare `len(daily) == 2` in front of it would fail with no explanation of what to do.
    assert daily["ts"].nunique() == 1, "fixture: both v8 bars must floor onto one date key"
    assert daily["ts"].duplicated().sum() == 1, (
        "yahoo_chart now dedups — remove it from PASSES_DUPLICATE_TS_THROUGH and retire this pin"
    )
    assert len(daily) == 2, (
        "yahoo_chart now dedups — remove it from PASSES_DUPLICATE_TS_THROUGH and retire this pin"
    )


def test_spliced_cn_crashes_when_either_side_has_a_duplicate_timestamp() -> None:
    """The sharpest thing the shared contract turned up, pinned on its own because it is a
    failure rather than a divergence.

    ``SplicedCnSource`` is described by its own module docstring as "THE single A-share bars
    seam" — every CN consumer reads through it. It composes two adapters that both pass
    duplicate timestamps through (``cn_stock``, ``akshare_cn`` — see
    :data:`PASSES_DUPLICATE_TS_THROUGH`) and hands them to ``cn_splice.splice_bars``, which
    rebases on the latest common date with::

        ratio = float(j.loc[anchor, "close"]) / float(a.loc[anchor, "close"])

    A duplicated anchor date makes ``.loc`` return a Series, and ``float()`` on a Series raises
    ``TypeError: cannot convert the series to <class 'float'>``.

    Two things make this reachable rather than theoretical. First, neither constituent adapter
    dedups, so a repeated row in the jqdata parquet or a re-sent date from AkShare arrives
    intact. Second, ``SplicedCnSource.fetch_bars`` wraps only the *AkShare fetch* in its
    ``try/except Exception: return hist`` fallback — the ``splice_bars`` call sits OUTSIDE that
    guard, so this TypeError propagates to the caller instead of degrading to jqdata-only the
    way the seam's other failure modes do. (``splice_guidance``, directly below it in the same
    module, does dedup its key — so the omission is specific to bars.)

    Asserted as-is. This test is not the fix and must not be read as endorsing the behavior; it
    exists so the fix, when it lands, has to come here and say so."""
    from quant.data.cn_splice import splice_bars

    def bars(dates: list[str]) -> pd.DataFrame:
        n = len(dates)
        return pd.DataFrame(
            {
                "ts": pd.to_datetime(dates, utc=True),
                "open": [1.0] * n,
                "high": [2.0] * n,
                "low": [0.5] * n,
                "close": [1.5] * n,
                "volume": [_VOL] * n,
            }
        )

    def expect_typeerror(jq: pd.DataFrame, ak: pd.DataFrame, case: str) -> None:
        """``pytest.raises`` takes no failure message of its own, and this is the heaviest
        divergence in the file — the one case that must not fail as a bare "DID NOT RAISE"."""
        try:
            splice_bars(jq, ak)
        except TypeError as exc:
            assert "convert the series" in str(exc), f"{case}: unexpected TypeError ({exc})"
            return
        pytest.fail(
            f"splice_bars no longer raises on a duplicate ts ({case}) — if it was fixed, remove "
            "spliced_cn from CRASHES_ON_DUPLICATE_TS (it belongs in the dedup or pass-through "
            "set now) and retire this pin"
        )

    dup = ["2024-01-02", "2024-01-03", "2024-01-03"]
    expect_typeerror(bars(dup), bars(dup), "both sides duplicated")
    # ...and it is not an artifact of both sides being duplicated: one side is enough.
    expect_typeerror(bars(["2024-01-02", "2024-01-03"]), bars(dup), "increment side only")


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
