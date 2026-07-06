"""us_ohlcv_panels — the US L2 OHLCV builder (lake L1 + SP500 PIT mask + clean).

The CN analog is cn_ashare.cn_ohlcv_panels; this is its US twin so qlib mining,
run_experiment gating, and deployment all consume ONE survivorship-free, cleaned,
PIT-masked universe instead of each caller re-masking L1 by hand. Layer isolation:
this reads the lake (L1 adjusted bars) and applies the L2 treatments; it never
touches raw L0 parquet.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import pytest

from quant.data.panel import us_ohlcv_panels
from quant.data.universe import SP500Universe

FIELDS = ["open", "high", "low", "close", "volume", "vwap"]


@pytest.fixture()
def lake_and_universe(tmp_path: Path) -> tuple[Path, SP500Universe]:
    eod = tmp_path / "raw" / "eodhd" / "eod" / "US"
    eod.mkdir(parents=True)
    dates = pd.bdate_range("2020-01-02", periods=300)
    for code, base in [("KEEP", 100.0), ("EXIT", 50.0), ("LATE", 30.0)]:
        px = base + pd.Series(range(len(dates)), dtype=float).values * 0.1
        pd.DataFrame(
            {
                "date": dates.strftime("%Y-%m-%d"),
                "open": px * 0.999,
                "high": px * 1.01,
                "low": px * 0.99,
                "close": px,
                "adjusted_close": px,
                "volume": [1_000_000.0] * len(dates),
            }
        ).to_parquet(eod / f"{code}.parquet", index=False)
    lists = tmp_path / "raw" / "eodhd" / "symbol_lists"
    lists.mkdir(parents=True)
    lists.joinpath("US.json").write_text(
        json.dumps([{"Code": c, "Type": "Common Stock"} for c in ("KEEP", "EXIT", "LATE")])
    )
    lists.joinpath("US_delisted.json").write_text("[]")
    # KEEP: whole window; EXIT: leaves mid-window; LATE: joins mid-window.
    const = tmp_path / "constituents.csv"
    const.write_text(
        "ticker,start_date,end_date\n"
        "KEEP,2019-01-01,\n"
        "EXIT,2019-01-01,2020-06-01\n"
        "LATE,2020-06-01,\n"
    )
    return tmp_path, SP500Universe(path=const)


def test_returns_all_fields_on_shared_grid(lake_and_universe) -> None:  # type: ignore[no-untyped-def]
    root, uni = lake_and_universe
    panels = us_ohlcv_panels(
        datetime(2020, 1, 1, tzinfo=UTC),
        datetime(2021, 6, 30, tzinfo=UTC),
        lake_root=root,
        universe=uni,
    )
    assert set(panels) == set(FIELDS)
    close = panels["close"]
    for f in FIELDS:
        assert panels[f].index.equals(close.index)
        assert list(panels[f].columns) == list(close.columns)


def test_pit_mask_nans_non_members(lake_and_universe) -> None:  # type: ignore[no-untyped-def]
    root, uni = lake_and_universe
    panels = us_ohlcv_panels(
        datetime(2020, 1, 1, tzinfo=UTC),
        datetime(2021, 6, 30, tzinfo=UTC),
        lake_root=root,
        universe=uni,
    )
    close = panels["close"]
    early, late = pd.Timestamp("2020-02-03", tz="UTC"), pd.Timestamp("2020-09-01", tz="UTC")
    # EXIT is a member early, gone late; LATE is the mirror. KEEP always present.
    assert pd.notna(close.loc[early, "EXIT"]) and pd.isna(close.loc[late, "EXIT"])
    assert pd.isna(close.loc[early, "LATE"]) and pd.notna(close.loc[late, "LATE"])
    assert pd.notna(close.loc[early, "KEEP"]) and pd.notna(close.loc[late, "KEEP"])


def test_vwap_is_typical_price(lake_and_universe) -> None:  # type: ignore[no-untyped-def]
    root, uni = lake_and_universe
    panels = us_ohlcv_panels(
        datetime(2020, 1, 1, tzinfo=UTC),
        datetime(2021, 6, 30, tzinfo=UTC),
        lake_root=root,
        universe=uni,
    )
    d = pd.Timestamp("2020-02-03", tz="UTC")
    expected = (panels["high"] + panels["low"] + panels["close"]) / 3.0
    pd.testing.assert_series_equal(panels["vwap"].loc[d], expected.loc[d], check_names=False)


def test_empty_lake_returns_empty_not_crash(tmp_path: Path) -> None:
    (tmp_path / "raw" / "eodhd" / "symbol_lists").mkdir(parents=True)
    (tmp_path / "raw" / "eodhd" / "symbol_lists" / "US.json").write_text("[]")
    (tmp_path / "raw" / "eodhd" / "symbol_lists" / "US_delisted.json").write_text("[]")
    const = tmp_path / "c.csv"
    const.write_text("ticker,start_date,end_date\nKEEP,2019-01-01,\n")
    panels = us_ohlcv_panels(
        datetime(2020, 1, 1, tzinfo=UTC),
        datetime(2021, 1, 1, tzinfo=UTC),
        lake_root=tmp_path,
        universe=SP500Universe(path=const),
    )
    assert set(panels) == set(FIELDS)
    assert panels["close"].empty
