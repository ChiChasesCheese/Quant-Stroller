"""CNStockSource: read the fornax jqdata A-share parquet into the canonical bars contract."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.sources.cn_stock_src import CNStockSource

_START = datetime(2024, 1, 1, tzinfo=UTC)
_END = datetime(2024, 1, 10, tzinfo=UTC)


def _make_fixture(root: Path, code: str = "000001") -> None:
    pdir = root / "daily" / "price"
    pdir.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04"]),
            "open": [10.0, 11.0, 12.0],
            "high": [10.5, 11.5, 12.5],
            "low": [9.5, 10.5, 11.5],
            "close": [10.0, 11.0, 12.0],
            "volume": [1000.0, 5.0, 2000.0],
            "factor": [2.0, 2.0, 2.0],
            "paused": [0.0, 1.0, 0.0],  # middle day suspended -> dropped
        }
    )
    df.to_parquet(pdir / f"{code}.parquet")


def test_fetch_bars_backadjusts_and_drops_paused(tmp_path: Path) -> None:
    _make_fixture(tmp_path)
    bars = CNStockSource(root=tmp_path).fetch_bars(Symbol.parse("cn.stock.000001"), _START, _END)
    assert list(bars.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert len(bars) == 2  # paused day removed
    # back-adjusted price = raw * factor (factor 2.0): close 10->20, 12->24
    assert bars["close"].tolist() == [20.0, 24.0]
    assert bars["open"].tolist() == [20.0, 24.0]
    assert str(bars["ts"].dt.tz) == "UTC"
    assert bars["ts"].is_monotonic_increasing


def test_fetch_bars_adjusts_via_pre_close(tmp_path: Path) -> None:
    pdir = tmp_path / "daily" / "price"
    pdir.mkdir(parents=True, exist_ok=True)
    # day3 is ex-dividend: pre_close (11) < prior close (12) — the 1.0 gap is a distribution, not
    # a price drop. The true return is 13.2/11-1 = +20%, NOT the naive 13.2/12-1 = +10%.
    pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04"]),
            "open": [10.0, 12.0, 13.2],
            "high": [10.0, 12.0, 13.2],
            "low": [10.0, 12.0, 13.2],
            "close": [10.0, 12.0, 13.2],
            "pre_close": [10.0, 10.0, 11.0],
            "paused": [0.0, 0.0, 0.0],
        }
    ).to_parquet(pdir / "000002.parquet")
    bars = CNStockSource(root=tmp_path).fetch_bars(Symbol.parse("cn.stock.000002"), _START, _END)
    # back-adjusted via pre_close: 10 -> 10*1.2=12 -> 12*1.2=14.4 (the ex-div day's true +20% kept)
    assert bars["close"].round(4).tolist() == [10.0, 12.0, 14.4]
    # the resulting returns are corporate-action-correct, not naive close-to-close (+20%, +20%)
    assert bars["close"].pct_change().round(4).dropna().tolist() == [0.2, 0.2]


def test_fetch_bars_filters_to_window(tmp_path: Path) -> None:
    _make_fixture(tmp_path)
    bars = CNStockSource(root=tmp_path).fetch_bars(
        Symbol.parse("cn.stock.000001"),
        datetime(2024, 1, 4, tzinfo=UTC),
        _END,
    )
    assert bars["close"].tolist() == [24.0]  # only the 01-04 bar in range


def test_missing_file_returns_empty_with_schema(tmp_path: Path) -> None:
    bars = CNStockSource(root=tmp_path).fetch_bars(Symbol.parse("cn.stock.999999"), _START, _END)
    assert bars.empty
    assert list(bars.columns) == ["ts", "open", "high", "low", "close", "volume"]


def test_resolves_exchange_suffixed_filename(tmp_path: Path) -> None:
    # fornax files are <code>.XSHE/.XSHG.parquet — code "000001" must still resolve
    _make_fixture(tmp_path, code="000001.XSHE")
    bars = CNStockSource(root=tmp_path).fetch_bars(Symbol.parse("cn.stock.000001"), _START, _END)
    assert bars["close"].tolist() == [20.0, 24.0]


def test_supports_only_cn_stock() -> None:
    src = CNStockSource()
    assert src.supports(Symbol.parse("cn.stock.000001"))
    assert not src.supports(Symbol.parse("us.stock.AAPL"))


def test_rejects_non_daily(tmp_path: Path) -> None:
    _make_fixture(tmp_path)
    import pytest

    with pytest.raises(ValueError):
        CNStockSource(root=tmp_path).fetch_bars(
            Symbol.parse("cn.stock.000001"), _START, _END, timeframe="1m"
        )


def test_default_source_for_cn_is_cn_stock_source() -> None:
    from quant.data.ingest import default_source_for

    src = default_source_for(Symbol.parse("cn.stock.000001"))
    assert isinstance(src, CNStockSource)


def test_fetch_bars_accepts_naive_and_str_window(tmp_path: Path) -> None:
    """Naive datetime / string date windows (the real shape from research scripts and the panel
    entry point) do not blow up and filter correctly.

    Regression pin: previously ``out["ts"] >= pd.Timestamp(start)`` compared a tz-aware ts column
    with naive input and raised TypeError -- on fornax ``ohlcv_panels("cn.stock", "2024-01-01",
    ...)`` died on the first call (cn_ashare passes the caller's window down as-is). Fix =
    normalize through the shared to_utc.
    """
    _make_fixture(tmp_path)
    src = CNStockSource(root=tmp_path)
    bars = src.fetch_bars(Symbol.parse("cn.stock.000001"), datetime(2024, 1, 4), _END)
    assert bars["close"].tolist() == [24.0]
    bars2 = src.fetch_bars(Symbol.parse("cn.stock.000001"), "2024-01-04", "2024-12-31")  # type: ignore[arg-type]
    assert bars2["close"].tolist() == [24.0]
