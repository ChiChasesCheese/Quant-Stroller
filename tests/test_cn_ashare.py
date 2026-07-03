"""cn_ashare.cn_panel — the deep A-share research-data module, driven by a fixture dataset."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.data.cn_ashare import cn_ohlcv_panels, cn_panel

_DATES = ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]
_START, _END = datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 1, 10, tzinfo=UTC)


def _ts(d: str) -> pd.Timestamp:
    return pd.Timestamp(d, tz="UTC")


def _make_dataset(root: Path) -> None:
    pdir = root / "daily" / "price"
    pdir.mkdir(parents=True, exist_ok=True)
    # A (000001): ex-dividend each day (pre_close < prior close) → true +20%/day, adj 10→12→14.4→17.28
    pd.DataFrame(
        {
            "date": pd.to_datetime(_DATES),
            "close": [10.0, 12.0, 13.2, 14.52],
            "pre_close": [10.0, 10.0, 11.0, 12.1],
            "paused": [0.0] * 4,
        }
    ).to_parquet(pdir / "000001.parquet")
    # B (000002): plain, but dropped from the index at the 01-04 rebalance (survivorship test)
    pd.DataFrame(
        {
            "date": pd.to_datetime(_DATES),
            "close": [20.0, 21.0, 22.0, 23.0],
            "pre_close": [20.0, 20.0, 21.0, 22.0],
            "paused": [0.0] * 4,
        }
    ).to_parquet(pdir / "000002.parquet")
    idir = root / "index"
    idir.mkdir(parents=True, exist_ok=True)
    # hs300: {A,B} at 01-02, then only {A} at the 01-04 rebalance (B leaves)
    pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-02", "2024-01-02", "2024-01-04"]),
            "code": ["000001", "000002", "000001"],
        }
    ).to_parquet(idir / "components_hs300.parquet")
    fdir = root / "financials"
    fdir.mkdir(parents=True, exist_ok=True)
    # A reports roe on pubDate 01-03 → unknown before then (lookahead test)
    pd.DataFrame(
        {"code": ["000001"], "pubDate": pd.to_datetime(["2024-01-03"]), "roe": [0.15]}
    ).to_parquet(fdir / "indicator.parquet")
    vdir = root / "daily" / "valuation"
    vdir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {
            "code": ["000001"] * 4 + ["000002"] * 4,
            "day": pd.to_datetime(_DATES * 2),
            "turnover_ratio": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0],
        }
    ).to_parquet(vdir / "valuation_2024.parquet")


def test_cn_panel_adjusts_close_via_pre_close(tmp_path: Path) -> None:
    _make_dataset(tmp_path)
    p = cn_panel("hs300", root=tmp_path, start=_START, end=_END)
    a = p.close["000001"]
    assert a.loc[_ts("2024-01-02")] == 10.0
    assert round(a.loc[_ts("2024-01-04")], 4) == 14.4  # 10 * 1.2 * 1.2 (ex-div returns kept)


def test_cn_panel_is_survivorship_free(tmp_path: Path) -> None:
    _make_dataset(tmp_path)
    p = cn_panel("hs300", root=tmp_path, start=_START, end=_END)
    b = p.close["000002"]
    assert pd.notna(b.loc[_ts("2024-01-03")])  # still a member
    assert pd.isna(b.loc[_ts("2024-01-04")])  # dropped at the 01-04 rebalance -> NaN (liquidated)
    assert bool(p.members.loc[_ts("2024-01-03"), "000002"])
    assert not bool(p.members.loc[_ts("2024-01-04"), "000002"])


def test_cn_panel_fundamental_is_point_in_time(tmp_path: Path) -> None:
    _make_dataset(tmp_path)
    p = cn_panel("hs300", root=tmp_path, start=_START, end=_END)
    roe = p.fundamental("roe")["000001"]
    assert pd.isna(roe.loc[_ts("2024-01-02")])  # not yet published -> no lookahead
    assert roe.loc[_ts("2024-01-03")] == 0.15  # known from pubDate onward
    assert roe.loc[_ts("2024-01-05")] == 0.15  # forward-filled


def test_cn_panel_valuation_masked(tmp_path: Path) -> None:
    _make_dataset(tmp_path)
    p = cn_panel("hs300", root=tmp_path, start=_START, end=_END)
    t = p.valuation("turnover_ratio")
    assert t.loc[_ts("2024-01-02"), "000001"] == 1.0
    assert pd.isna(t.loc[_ts("2024-01-04"), "000002"])  # B not a member there -> masked


def test_cn_ohlcv_panels_aligned_with_vwap(tmp_path: Path) -> None:
    dates = pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04"])
    pdir = tmp_path / "daily" / "price"
    pdir.mkdir(parents=True, exist_ok=True)
    for code, base in [("000001", 10.0), ("000002", 20.0)]:
        pd.DataFrame(
            {
                "date": dates,
                "open": [base, base, base],
                "high": [base + 1, base + 1, base + 1],
                "low": [base - 1, base - 1, base - 1],
                "close": [base, base + 0.5, base + 1.0],
                "volume": [1000.0, 2000.0, 3000.0],
                "pre_close": [base, base, base],
                "paused": [0.0, 0.0, 0.0],
            }
        ).to_parquet(pdir / f"{code}.parquet")
    idir = tmp_path / "index"
    idir.mkdir(exist_ok=True)
    pd.DataFrame(
        {"date": pd.to_datetime(["2024-01-02", "2024-01-02"]), "code": ["000001", "000002"]}
    ).to_parquet(idir / "components_hs300.parquet")

    p = cn_ohlcv_panels("hs300", root=tmp_path, start=_START, end=_END)
    assert {"open", "high", "low", "close", "volume", "vwap"} <= set(p)
    assert p["close"].shape[1] == 2  # both index members
    for f in ("open", "high", "low", "volume", "vwap"):
        assert list(p[f].columns) == list(p["close"].columns)  # aligned grid
        assert p[f].index.equals(p["close"].index)
    pd.testing.assert_frame_equal(p["vwap"], (p["high"] + p["low"] + p["close"]) / 3.0)


def test_fundamental_carries_earlier_announcers_forward(tmp_path: Path) -> None:
    """Regression: two codes announcing on DIFFERENT dates must both be visible afterwards
    (reindex(method='ffill') alone picks whole rows and drops earlier announcers)."""
    _make_dataset(tmp_path)
    fdir = tmp_path / "financials"
    pd.DataFrame(
        {
            "code": ["000001", "000002"],
            "pubDate": pd.to_datetime(["2024-01-02", "2024-01-04"]),
            "roe": [0.15, 0.30],
        }
    ).to_parquet(fdir / "indicator.parquet")
    p = cn_panel("hs300", root=tmp_path, start=_START, end=_END)
    roe = p.fundamental("roe")
    # on 01-04 (B's announcement day) A's earlier announcement must STILL be visible
    assert roe.loc[_ts("2024-01-04"), "000001"] == 0.15


def test_fundamental_restatement_latest_wins(tmp_path: Path) -> None:
    """Corner: the same code announces twice (restatement) — after the second pubDate the
    LATEST value must win; between the two, the first value holds."""
    _make_dataset(tmp_path)
    pd.DataFrame(
        {
            "code": ["000001", "000001"],
            "pubDate": pd.to_datetime(["2024-01-02", "2024-01-04"]),
            "roe": [0.10, 0.99],
        }
    ).to_parquet(tmp_path / "financials" / "indicator.parquet")
    roe = cn_panel("hs300", root=tmp_path, start=_START, end=_END).fundamental("roe")
    assert roe.loc[_ts("2024-01-03"), "000001"] == 0.10  # between announcements
    assert roe.loc[_ts("2024-01-04"), "000001"] == 0.99  # restatement wins from its pubDate


def test_membership_join_at_later_rebalance(tmp_path: Path) -> None:
    """Corner: a code joining at the SECOND rebalance is masked before it and live after."""
    _make_dataset(tmp_path)
    pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-02", "2024-01-04", "2024-01-04"]),
            "code": ["000001", "000001", "000002"],  # B joins at 01-04
        }
    ).to_parquet(tmp_path / "index" / "components_hs300.parquet")
    p = cn_panel("hs300", root=tmp_path, start=_START, end=_END)
    assert pd.isna(p.close.loc[_ts("2024-01-03"), "000002"])  # not yet a member
    assert not pd.isna(p.close.loc[_ts("2024-01-04"), "000002"])  # live from the rebalance


def test_valuation_missing_day_stays_nan(tmp_path: Path) -> None:
    """Pin: a valuation gap (e.g. suspension) stays NaN — reindex must NOT forward-fill
    daily valuation (unlike fundamentals, a missing day means no data that day)."""
    _make_dataset(tmp_path)
    vdir = tmp_path / "daily" / "valuation"
    for old in vdir.glob("*.parquet"):  # _make_dataset seeds valuation; reader globs ALL files
        old.unlink()
    pd.DataFrame(
        {
            "code": ["000001", "000001"],
            "day": pd.to_datetime(["2024-01-02", "2024-01-04"]),  # 01-03 gap
            "turnover_ratio": [1.0, 3.0],
        }
    ).to_parquet(vdir / "v.parquet")
    t = cn_panel("hs300", root=tmp_path, start=_START, end=_END).valuation("turnover_ratio")
    assert t.loc[_ts("2024-01-02"), "000001"] == 1.0
    assert pd.isna(t.loc[_ts("2024-01-03"), "000001"])  # gap stays NaN, no silent ffill
    assert t.loc[_ts("2024-01-04"), "000001"] == 3.0
