"""CNFuturesSource: read the fornax jqdata per-contract futures parquet into the bars contract.

Mirrors tests/data/test_cn_stock_source.py; the futures-specific rules are raw (unadjusted)
prices, calendar-padding NaN rows dropped, and vendor continuous splices refused.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quant.core.symbols import Symbol
from quant.data.sources.cn_futures_src import CNFuturesSource, is_continuous_splice

_START = datetime(2024, 1, 1, tzinfo=UTC)
_END = datetime(2024, 1, 10, tzinfo=UTC)
_IC = Symbol.parse("cn.futures.IC2401.CCFX")


def _make_fixture(root: Path, code: str = "IC2401.CCFX") -> None:
    ddir = root / "cn_futures" / "daily"
    ddir.mkdir(parents=True, exist_ok=True)
    nan = np.nan
    pd.DataFrame(
        {
            # the archive pads the whole exchange calendar: 01-02 is before listing (all NaN)
            "date": pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]),
            "open": [nan, 5000.0, 5100.2, 5050.0],
            "close": [nan, 5010.0, 5090.4, 5060.0],
            "high": [nan, 5020.0, 5110.0, 5070.0],
            "low": [nan, 4990.0, 5080.0, 5040.0],
            "volume": [nan, 100.0, 200.0, 150.0],
            "money": [nan, 1.0e8, 2.0e8, 1.5e8],
            "open_interest": [nan, 1000.0, 1100.0, 1050.0],
            "high_limit": [nan, 5500.0, 5511.0, 5599.0],
            "low_limit": [nan, 4500.0, 4509.0, 4581.0],
            # prior SETTLEMENT, deliberately != prior close: must NOT be used to adjust
            "pre_close": [nan, 5000.0, 4999.0, 5099.0],
        }
    ).to_parquet(ddir / f"{code}.parquet")


def test_fetch_bars_returns_raw_prices_and_drops_padding(tmp_path: Path) -> None:
    _make_fixture(tmp_path)
    bars = CNFuturesSource(root=tmp_path).fetch_bars(_IC, _START, _END)
    assert list(bars.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert len(bars) == 3  # the pre-listing NaN row is dropped
    # raw contract prices — no pre_close back-adjustment (pre_close is the prior settlement)
    assert bars["close"].tolist() == [5010.0, 5090.4, 5060.0]
    assert bars["open"].tolist() == [5000.0, 5100.2, 5050.0]
    assert str(bars["ts"].dt.tz) == "UTC"
    assert bars["ts"].is_monotonic_increasing


def test_volume_is_in_index_units_so_close_x_volume_is_turnover(tmp_path: Path) -> None:
    # 100 contracts x 200 CNY/pt = 20_000 index units -- the unit an order qty is sized in
    # (lot_size 200 = one contract), so the event engine's depth model sees the real liquidity.
    _make_fixture(tmp_path)
    bars = CNFuturesSource(root=tmp_path).fetch_bars(_IC, _START, _END)
    assert bars["volume"].tolist() == [20_000.0, 40_000.0, 30_000.0]


@pytest.mark.parametrize("code", ["IF2401.CCFX", "IH2401.CCFX", "RB2401.XSGE"])
def test_varieties_with_another_multiplier_are_refused(tmp_path: Path, code: str) -> None:
    _make_fixture(tmp_path, code=code)
    with pytest.raises(ValueError, match="sized for"):
        CNFuturesSource(root=tmp_path).fetch_bars(Symbol.parse(f"cn.futures.{code}"), _START, _END)


def test_fetch_bars_filters_to_window(tmp_path: Path) -> None:
    _make_fixture(tmp_path)
    bars = CNFuturesSource(root=tmp_path).fetch_bars(_IC, datetime(2024, 1, 4, tzinfo=UTC), _END)
    assert bars["close"].tolist() == [5090.4, 5060.0]


def test_missing_file_returns_empty_with_schema(tmp_path: Path) -> None:
    bars = CNFuturesSource(root=tmp_path).fetch_bars(_IC, _START, _END)
    assert bars.empty
    assert list(bars.columns) == ["ts", "open", "high", "low", "close", "volume"]


@pytest.mark.parametrize("code", ["IC9999.CCFX", "IC8888.CCFX", "IM0000.CCFX"])
def test_vendor_continuous_splice_is_refused(tmp_path: Path, code: str) -> None:
    # qs-2ytu.4 run 1: a contract glob let IC9999 through and the rule "held" the splice
    # for 11 years. A splice is never one tradable instrument.
    _make_fixture(tmp_path, code=code)
    assert is_continuous_splice(code)
    with pytest.raises(ValueError, match="continuous"):
        CNFuturesSource(root=tmp_path).fetch_bars(Symbol.parse(f"cn.futures.{code}"), _START, _END)


def test_dated_contracts_are_not_splices() -> None:
    assert not is_continuous_splice("IC2509.CCFX")
    assert not is_continuous_splice("IM2212")


def test_supports_only_cn_futures() -> None:
    src = CNFuturesSource()
    assert src.supports(_IC)
    assert not src.supports(Symbol.parse("cn.stock.000001"))
    with pytest.raises(ValueError):
        src.fetch_bars(Symbol.parse("cn.stock.000001"), _START, _END)


def test_rejects_non_daily(tmp_path: Path) -> None:
    _make_fixture(tmp_path)
    with pytest.raises(ValueError):
        CNFuturesSource(root=tmp_path).fetch_bars(_IC, _START, _END, timeframe="1m")


def test_default_source_for_cn_futures_is_cn_futures_source() -> None:
    from quant.data.ingest import default_source_for

    assert isinstance(default_source_for(_IC), CNFuturesSource)


def test_variety_daily_returns_dated_contracts_only(tmp_path: Path) -> None:
    """All dated contracts of a variety in long format; splices and other varieties excluded."""
    from quant.data.sources.cn_futures_src import cn_futures_variety_daily

    for code in ("IC2401.CCFX", "IC2402.CCFX", "IC9999.CCFX", "IF2401.CCFX"):
        _make_fixture(tmp_path, code=code)
    df = cn_futures_variety_daily("IC", root=tmp_path)
    assert list(df.columns) == ["ts", "code", "open", "close", "volume", "open_interest"]
    assert set(df["code"]) == {"IC2401.CCFX", "IC2402.CCFX"}
    assert len(df) == 6  # 3 traded days x 2 contracts; the NaN padding row is dropped
    assert df["ts"].dt.tz is not None and df["ts"].is_monotonic_increasing
    assert cn_futures_variety_daily("IH", root=tmp_path).empty
