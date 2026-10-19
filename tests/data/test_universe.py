"""Tests for point-in-time S&P 500 membership and the masked close panel."""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.base import DataSource
from quant.data.storage.csv_store import CsvBarStore
from quant.data.universe import SP500Universe, sp500_close_panel

# AAA: in then dropped mid-2020. BBB: joined mid-2020, still in. CCC: in, dropped, re-entered.
_CSV = """ticker,start_date,end_date
AAA,2020-01-01,2020-06-30
BBB,2020-03-01,
CCC,2019-01-01,2020-02-28
CCC,2020-09-01,
"""


def _universe(tmp_path) -> SP500Universe:  # type: ignore[no-untyped-def]
    p = tmp_path / "constituents.csv"
    p.write_text(_CSV)
    return SP500Universe(path=p)


def test_members_on(tmp_path) -> None:  # type: ignore[no-untyped-def]
    u = _universe(tmp_path)
    assert u.members_on("2020-01-15") == {"AAA", "CCC"}
    assert u.members_on("2020-04-01") == {"AAA", "BBB"}  # CCC in its gap
    assert u.members_on("2020-10-01") == {"BBB", "CCC"}  # AAA dropped, CCC re-entered
    assert u.members_on("2019-06-01") == {"CCC"}


def test_tickers_in_range(tmp_path) -> None:  # type: ignore[no-untyped-def]
    u = _universe(tmp_path)
    assert u.tickers_in_range("2020-01-01", "2020-12-31") == ["AAA", "BBB", "CCC"]
    assert u.tickers_in_range("2019-01-01", "2019-12-31") == ["CCC"]
    assert u.tickers_in_range("2020-07-01", "2020-08-31") == ["BBB"]  # AAA gone, CCC not back


def test_membership_matrix(tmp_path) -> None:  # type: ignore[no-untyped-def]
    u = _universe(tmp_path)
    dates = pd.date_range("2020-01-01", "2020-12-31", freq="MS", tz="UTC")
    m = u.membership_matrix(dates)
    assert list(m.columns) == ["AAA", "BBB", "CCC"]
    assert bool(m.loc["2020-01-01", "AAA"]) is True
    assert bool(m.loc["2020-07-01", "AAA"]) is False  # dropped 2020-06-30
    assert bool(m.loc["2020-02-01", "BBB"]) is False  # joins 2020-03-01
    assert bool(m.loc["2020-04-01", "CCC"]) is False  # in its gap
    assert bool(m.loc["2020-10-01", "CCC"]) is True  # re-entered


class _StubSource(DataSource):
    name = "stub"
    supported_markets = ("us.stock",)

    def fetch_bars(
        self, symbol: Symbol, start: datetime, end: datetime, timeframe: str = "1d"
    ) -> pd.DataFrame:
        if symbol.code == "CCC":  # simulate a purged/bankrupt ticker
            return pd.DataFrame(columns=["ts", "open", "high", "low", "close", "volume"])
        idx = pd.date_range(start, end, freq="MS", tz="UTC")
        return pd.DataFrame(
            {"ts": idx, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0}
        )


def test_sp500_close_panel_masks_and_reports_missing(tmp_path) -> None:  # type: ignore[no-untyped-def]
    u = _universe(tmp_path)
    close, _membership, missing = sp500_close_panel(
        datetime(2020, 1, 1, tzinfo=UTC),
        datetime(2020, 12, 31, tzinfo=UTC),
        store=CsvBarStore(root=tmp_path / "cache"),
        source=_StubSource(),
        universe=u,
    )
    assert missing == ["CCC"]  # no price data → reported, not crashed
    assert set(close.columns) == {"AAA", "BBB"}
    # non-member cells are NaN'd: AAA after it was dropped, BBB before it joined
    assert pd.isna(close.loc["2020-07-01", "AAA"])
    assert close.loc["2020-01-01", "AAA"] == 1.0
    assert pd.isna(close.loc["2020-01-01", "BBB"])
    assert close.loc["2020-04-01", "BBB"] == 1.0


def test_broad_us_universe_is_a_membership_universe(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # qs-kuuy: BroadUSUniverse reuses the (ticker,start_date,end_date) mechanics but membership
    # = each name's TRADING period, so a broad small-cap panel flows through us_ohlcv_panels.
    from quant.data.universe import BroadUSUniverse

    csv = tmp_path / "broad.csv"
    csv.write_text("ticker,start_date,end_date\nSMALL,2015-01-02,2019-06-30\nBIG,2010-01-04,\n")
    uni = BroadUSUniverse(csv)
    assert set(uni.tickers_in_range("2016-01-01", "2016-12-31")) == {"SMALL", "BIG"}
    # SMALL delisted 2019-06 → not a member after (survivorship-free: held only while trading)
    assert uni.members_on("2020-01-01") == {"BIG"}
    dates = pd.date_range("2015-01-05", "2020-01-06", freq="YS", tz="UTC")
    m = uni.membership_matrix(dates)
    assert bool(m.loc[dates[0], "SMALL"]) and not bool(m.loc[dates[-1], "SMALL"])
    assert m["BIG"].all()  # BIG trades the whole span


def test_na_like_tickers_survive_the_constituents_csv(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """pandas' default NA tokens are real tickers (NA, NAN, NULL); they must not become NaN."""
    from quant.data.universe import SP500Universe

    p = tmp_path / "m.csv"
    p.write_text(
        "ticker,start_date,end_date\nNA,2020-01-01,\nNAN,2020-01-01,2021-01-01\nAAPL,2019-01-01,\n"
    )
    uni = SP500Universe(p)
    assert uni.tickers_in_range("2020-06-01", "2020-06-30") == ["AAPL", "NA", "NAN"]
    assert uni.members_on("2022-01-03") == {"AAPL", "NA"}  # empty end_date = still a member
