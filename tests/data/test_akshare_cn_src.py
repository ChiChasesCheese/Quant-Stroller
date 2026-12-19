"""AksharedCNSource: free East-money increment (hfq daily + guidance) → jqdata schema.

Zero-network: the akshare calls are injected as plain callables (the real source lazy-imports
akshare only when no injection is given), so these tests pin the normalization contract — code
mapping, column translation, hfq→canonical bars, guidance→fin_forecast schema — without a box.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd
import pytest

from quant.core.symbols import Symbol
from quant.data.sources.akshare_cn_src import (
    AksharedCNSource,
    ak_to_jq_code,
    jq_to_ak_code,
)

_START = datetime(2026, 6, 20, tzinfo=UTC)
_END = datetime(2026, 7, 14, tzinfo=UTC)


# --- code mapping (the jqdata <-> akshare seam) -------------------------------------------


def test_jq_to_ak_code_strips_exchange_suffix() -> None:
    assert jq_to_ak_code("000001.XSHE") == "000001"
    assert jq_to_ak_code("600000.XSHG") == "600000"
    assert jq_to_ak_code("000001") == "000001"  # already bare


def test_ak_to_jq_code_infers_exchange_from_prefix() -> None:
    # Shanghai: 60x / 68x (STAR) / 9xx (B-share)
    assert ak_to_jq_code("600000") == "600000.XSHG"
    assert ak_to_jq_code("688981") == "688981.XSHG"
    assert ak_to_jq_code("900901") == "900901.XSHG"
    # Shenzhen: 00x / 30x (ChiNext) / 2xx (B-share)
    assert ak_to_jq_code("000001") == "000001.XSHE"
    assert ak_to_jq_code("300750") == "300750.XSHE"
    assert ak_to_jq_code("200011") == "200011.XSHE"


def test_code_mapping_round_trips() -> None:
    for jq in ("000001.XSHE", "600000.XSHG", "300750.XSHE", "688981.XSHG"):
        assert ak_to_jq_code(jq_to_ak_code(jq)) == jq


# --- daily hfq bars -----------------------------------------------------------------------


def _fake_hist(
    symbol: str, period: str, start_date: str, end_date: str, adjust: str
) -> pd.DataFrame:
    """Mimic ak.stock_zh_a_hist's Chinese-column hfq frame."""
    assert adjust == "hfq"  # the source must ask for back-adjusted prices
    return pd.DataFrame(
        {
            "日期": ["2026-06-29", "2026-06-30", "2026-07-01"],
            "股票代码": [symbol, symbol, symbol],
            "开盘": [21.0, 22.0, 23.0],
            "收盘": [21.5, 22.5, 23.5],
            "最高": [21.8, 22.8, 23.8],
            "最低": [20.9, 21.9, 22.9],
            "成交量": [1000.0, 1100.0, 1200.0],
            "成交额": [1e7, 1.1e7, 1.2e7],
        }
    )


def test_fetch_bars_normalizes_hfq_to_canonical_schema() -> None:
    src = AksharedCNSource(hist_fn=_fake_hist)
    bars = src.fetch_bars(Symbol.parse("cn.stock.000001"), _START, _END)
    assert list(bars.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert bars["close"].tolist() == [21.5, 22.5, 23.5]
    assert bars["open"].tolist() == [21.0, 22.0, 23.0]
    assert str(bars["ts"].dt.tz) == "UTC"
    assert bars["ts"].is_monotonic_increasing


def test_fetch_bars_passes_bare_code_and_filters_window() -> None:
    seen: dict[str, str] = {}

    def spy(symbol: str, period: str, start_date: str, end_date: str, adjust: str) -> pd.DataFrame:
        seen["symbol"] = symbol
        seen["start"] = start_date
        return _fake_hist(symbol, period, start_date, end_date, adjust)

    src = AksharedCNSource(hist_fn=spy)
    bars = src.fetch_bars(
        Symbol.parse("cn.stock.000001.XSHE"), datetime(2026, 6, 30, tzinfo=UTC), _END
    )
    assert seen["symbol"] == "000001"  # akshare wants the bare 6-digit code
    assert bars["close"].tolist() == [22.5, 23.5]  # 06-29 filtered out by window


def _fake_sina(
    symbol: str, period: str, start_date: str, end_date: str, adjust: str
) -> pd.DataFrame:
    """Mimic ak.stock_zh_a_daily's English-column, date-indexed hfq frame (the Sina fallback)."""
    return pd.DataFrame(
        {
            "date": ["2026-06-29", "2026-06-30"],
            "open": [21.0, 22.0],
            "high": [21.8, 22.8],
            "low": [20.9, 21.9],
            "close": [21.5, 22.5],
            "volume": [1000.0, 1100.0],
            "amount": [1e7, 1.1e7],
            "outstanding_share": [1e9, 1e9],
            "turnover": [0.01, 0.011],
        }
    )


def test_fetch_bars_normalizes_sina_schema() -> None:
    """The Sina fallback's English/date schema normalizes to the same canonical bars contract."""
    src = AksharedCNSource(hist_fn=_fake_sina)
    bars = src.fetch_bars(Symbol.parse("cn.stock.000001"), _START, _END)
    assert list(bars.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert bars["close"].tolist() == [21.5, 22.5]
    assert str(bars["ts"].dt.tz) == "UTC"


def test_sina_symbol_prefix() -> None:
    from quant.data.sources.akshare_cn_src import _sina_symbol

    assert _sina_symbol("600000") == "sh600000"
    assert _sina_symbol("000001") == "sz000001"
    assert _sina_symbol("300750") == "sz300750"
    assert _sina_symbol("688981") == "sh688981"


def test_fetch_bars_empty_when_vendor_empty() -> None:
    src = AksharedCNSource(hist_fn=lambda *a, **k: pd.DataFrame())
    bars = src.fetch_bars(Symbol.parse("cn.stock.999999"), _START, _END)
    assert bars.empty
    assert list(bars.columns) == ["ts", "open", "high", "low", "close", "volume"]


def test_rejects_non_daily() -> None:
    src = AksharedCNSource(hist_fn=_fake_hist)
    with pytest.raises(ValueError):
        src.fetch_bars(Symbol.parse("cn.stock.000001"), _START, _END, timeframe="1m")


def test_supports_only_cn_stock() -> None:
    src = AksharedCNSource(hist_fn=_fake_hist)
    assert src.supports(Symbol.parse("cn.stock.000001"))
    assert not src.supports(Symbol.parse("us.stock.AAPL"))


# --- guidance (earnings guidance) → fin_forecast schema
# ---------------------------------------------


def _fake_yjyg(date: str) -> pd.DataFrame:
    """Mimic ak.stock_yjyg_em(date=...) — one report period, mixed indicators."""
    return pd.DataFrame(
        {
            "序号": [1, 2, 3],
            "股票代码": ["600000", "000001", "600000"],
            "股票简称": ["浦发银行", "平安银行", "浦发银行"],
            # only net-profit-attributable rows are guidance surprises we keep
            "预测指标": [
                "归属于上市公司股东的净利润",
                "归属于上市公司股东的净利润",
                "营业收入",  # dropped
            ],
            "业绩变动": [
                "预计2026年1-6月归属于上市公司股东的净利润盈利:8,270万元至8,790万元,同比上年增长:3.31%至9.8%。",
                "预计2026年1-6月归属于上市公司股东的净利润亏损:5,000万元至3,000万元,同比上年下降:120%至90%。",
                "预计2026年1-6月营业收入:58,400万元至62,000万元。",
            ],
            "预测数值": [8.53e7, -4e7, 6.02e8],
            "业绩变动幅度": [6.555, -105.0, 13.15],
            "业绩变动原因": [None, None, None],
            "预告类型": ["略增", "首亏", "略增"],
            "上年同期值": [8.005e7, 2.0e8, 5.32e8],
            "公告日期": ["2026-07-05", "2026-07-08", "2026-07-05"],
        }
    )


def test_guidance_normalizes_to_fin_forecast_schema() -> None:
    src = AksharedCNSource(yjyg_fn=_fake_yjyg)
    g = src.fetch_guidance(["20260630"])
    # fin_forecast consumer columns present
    for col in ("code", "end_date", "pub_date", "type", "profit_ratio_min", "profit_ratio_max"):
        assert col in g.columns
    # only the two net-profit rows survive (operating revenue dropped)
    assert len(g) == 2
    # code carries the jqdata exchange suffix again
    assert set(g["code"]) == {"600000.XSHG", "000001.XSHE"}
    # end_date comes from the query period, pub_date is the PIT announcement date
    row = g[g["code"] == "600000.XSHG"].iloc[0]
    assert str(row["end_date"].date()) == "2026-06-30"
    assert str(row["pub_date"].date()) == "2026-07-05"
    # growth guidance parsed positive: 3.31% .. 9.8%
    assert row["profit_ratio_min"] == pytest.approx(3.31)
    assert row["profit_ratio_max"] == pytest.approx(9.8)
    # profit range in yuan (10k yuan x 1e4)
    assert row["profit_min"] == pytest.approx(8270 * 1e4)
    assert row["profit_max"] == pytest.approx(8790 * 1e4)


def test_guidance_signs_a_decline() -> None:
    src = AksharedCNSource(yjyg_fn=_fake_yjyg)
    g = src.fetch_guidance(["20260630"])
    row = g[g["code"] == "000001.XSHE"].iloc[0]
    # "YoY decline: 120% to 90%" — a decline is negative YoY, ordered min<=max
    assert row["profit_ratio_min"] == pytest.approx(-120.0)
    assert row["profit_ratio_max"] == pytest.approx(-90.0)


def test_guidance_pubdate_is_pit_anchor_not_end_date() -> None:
    """The surprise becomes visible on pub_date, never on the fiscal end_date (lookahead)."""
    src = AksharedCNSource(yjyg_fn=_fake_yjyg)
    g = src.fetch_guidance(["20260630"])
    assert (g["pub_date"] > g["end_date"]).all()
