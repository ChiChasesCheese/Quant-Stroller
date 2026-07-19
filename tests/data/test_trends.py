"""Google Trends search-attention line — normalize / as-of store / PIT spec (signal #3).

Synthetic data only, zero network (pytrends is never imported). Trends interest is
re-normalized on every pull, so the store keeps every snapshot keyed by as_of and a
signal reads only ``as_of <= t`` — a later re-normalized pull must never leak into a
past signal. That death line is the whole point of the snapshot store.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.data.trends.base import RECORD_COLS
from quant.data.trends.source import normalize_iot

# ---- normalize a pytrends-shaped interest_over_time frame -----------------------


def _iot(dates: list[str], data: dict[str, list[float]], partial: list[bool] | None = None):
    idx = pd.DatetimeIndex(pd.to_datetime(dates))
    frame = pd.DataFrame(data, index=idx)
    frame["isPartial"] = partial if partial is not None else [False] * len(idx)
    return frame


def test_normalize_shapes_long_records_tagged_with_as_of() -> None:
    iot = _iot(["2024-01-01", "2024-01-08"], {"HBM": [40.0, 55.0]})
    as_of = pd.Timestamp("2024-01-10", tz="UTC")
    out = normalize_iot(iot, ["HBM"], as_of)
    assert list(out.columns) == RECORD_COLS
    assert len(out) == 2
    assert set(out["keyword"]) == {"HBM"}
    assert (out["as_of"] == as_of).all()
    assert out.iloc[0]["date"] == pd.Timestamp("2024-01-01", tz="UTC")
    assert out.iloc[1]["interest"] == 55.0


def test_normalize_drops_partial_tail() -> None:
    # the trailing in-progress bucket (isPartial) is revised upward → drop it
    iot = _iot(
        ["2024-01-01", "2024-01-08", "2024-01-15"],
        {"HBM": [40.0, 55.0, 60.0]},
        partial=[False, False, True],
    )
    out = normalize_iot(iot, ["HBM"], pd.Timestamp("2024-01-16", tz="UTC"))
    assert list(out["date"].dt.tz_convert("UTC").dt.date.astype(str)) == [
        "2024-01-01",
        "2024-01-08",
    ]


def test_normalize_keeps_only_requested_present_keywords() -> None:
    iot = _iot(["2024-01-01"], {"HBM": [40.0], "存储": [30.0]})
    out = normalize_iot(iot, ["HBM", "光互联"], pd.Timestamp("2024-01-02", tz="UTC"))
    assert set(out["keyword"]) == {"HBM"}  # 光互联 absent from the pull, 存储 not requested


def test_normalize_empty_returns_empty() -> None:
    out = normalize_iot(pd.DataFrame(), ["HBM"], pd.Timestamp("2024-01-02", tz="UTC"))
    assert out.empty
    assert list(out.columns) == RECORD_COLS


# ---- as-of snapshot store -------------------------------------------------------


def _snap(keyword: str, dates: list[str], vals: list[float], as_of: str) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "keyword": keyword,
            "date": pd.DatetimeIndex(pd.to_datetime(dates)).tz_localize("UTC"),
            "interest": [float(v) for v in vals],
            "as_of": pd.Timestamp(as_of, tz="UTC"),
        }
    )


def test_store_write_is_idempotent(tmp_path: Path) -> None:
    from quant.data.trends.store import TrendStore

    store = TrendStore(root=tmp_path)
    batch = _snap("HBM", ["2024-01-01", "2024-01-08"], [40, 55], "2024-01-10")
    assert store.write(batch) == 2
    store.write(batch)  # same snapshot re-ingested must not duplicate
    assert store.latest_as_of("HBM") == pd.Timestamp("2024-01-10", tz="UTC")


def test_read_as_of_returns_latest_snapshot_on_or_before(tmp_path: Path) -> None:
    from quant.data.trends.store import TrendStore

    store = TrendStore(root=tmp_path)
    # two pulls of the SAME history dates, re-normalized differently
    store.write(_snap("HBM", ["2024-01-01", "2024-02-01"], [40, 50], "2024-02-05"))
    store.write(_snap("HBM", ["2024-01-01", "2024-02-01"], [30, 90], "2024-03-05"))
    # reading as of Feb 20 sees ONLY the Feb 05 pull (30/90 pull is in the future)
    wide = store.read_as_of(["HBM"], pd.Timestamp("2024-02-20", tz="UTC"))
    assert wide["HBM"].tolist() == [40.0, 50.0]
    # reading as of Mar 20 sees the re-normalized Mar 05 pull
    wide2 = store.read_as_of(["HBM"], pd.Timestamp("2024-03-20", tz="UTC"))
    assert wide2["HBM"].tolist() == [30.0, 90.0]


def test_read_as_of_hides_future_pull_entirely(tmp_path: Path) -> None:
    from quant.data.trends.store import TrendStore

    store = TrendStore(root=tmp_path)
    store.write(_snap("HBM", ["2024-01-01"], [40], "2024-03-05"))
    # requested as_of is BEFORE the only pull → nothing visible (no lookahead)
    assert store.read_as_of(["HBM"], pd.Timestamp("2024-02-01", tz="UTC")).empty


def test_read_as_of_picks_per_keyword_latest(tmp_path: Path) -> None:
    from quant.data.trends.store import TrendStore

    store = TrendStore(root=tmp_path)
    store.write(_snap("HBM", ["2024-01-01"], [40], "2024-02-05"))
    store.write(_snap("存储", ["2024-01-01"], [70], "2024-01-20"))
    wide = store.read_as_of(["HBM", "存储"], pd.Timestamp("2024-02-10", tz="UTC"))
    assert wide.loc[pd.Timestamp("2024-01-01", tz="UTC"), "HBM"] == 40.0
    assert wide.loc[pd.Timestamp("2024-01-01", tz="UTC"), "存储"] == 70.0


# ---- pit: saturation state reads strictly as_of <= t ----------------------------


def test_saturation_reads_only_visible_snapshots(tmp_path: Path) -> None:
    from quant.data.trends.pit import saturation_state
    from quant.data.trends.store import TrendStore

    store = TrendStore(root=tmp_path)
    # a snapshot pulled 2024-03-01 covering a rising-then-falling series
    store.write(
        _snap(
            "HBM",
            ["2024-01-01", "2024-01-31", "2024-02-28"],
            [50.0, 100.0, 60.0],  # rolled over: 100 → 60
            "2024-03-01",
        )
    )
    dates = pd.DatetimeIndex(
        [pd.Timestamp("2024-02-15", tz="UTC"), pd.Timestamp("2024-03-05", tz="UTC")]
    )
    state = saturation_state(store, ["HBM"], dates, roc_days=30)
    # Feb 15: snapshot not pulled yet (as_of 2024-03-01 > t) → neutral 0
    assert state.loc[pd.Timestamp("2024-02-15", tz="UTC")] == 0.0
    # Mar 05: visible; latest (60) vs ~30d-ago (100) → negative RoC (saturation)
    assert state.loc[pd.Timestamp("2024-03-05", tz="UTC")] < 0.0


# ---- provider (the DataProvider seam) ------------------------------------------


def test_search_trend_provider_broadcasts_across_codes(tmp_path: Path) -> None:
    from quant.alpha.providers import SearchTrendProvider
    from quant.data.trends.store import TrendStore

    store = TrendStore(root=tmp_path)
    store.write(
        _snap("HBM", ["2024-01-01", "2024-01-31", "2024-02-28"], [50, 100, 60], "2024-03-01")
    )
    dates = pd.DatetimeIndex(
        [pd.Timestamp("2024-03-05", tz="UTC"), pd.Timestamp("2024-03-12", tz="UTC")]
    )
    codes = ["AAPL", "MSFT"]
    panels = SearchTrendProvider(
        "us.stock", keywords=["HBM"], store=store, dates=dates, codes=codes
    ).panels("us.stock")
    assert set(panels) == {"search_saturation"}
    panel = panels["search_saturation"]
    assert list(panel.columns) == codes
    assert (panel.nunique(axis=1) == 1).all()  # market-wide gauge, same across tickers


def test_search_trend_provider_no_visible_snapshot_keeps_axis_present(tmp_path: Path) -> None:
    from quant.alpha.providers import SearchTrendProvider
    from quant.data.trends.store import TrendStore

    store = TrendStore(root=tmp_path)  # empty store
    dates = pd.DatetimeIndex([pd.Timestamp("2024-03-05", tz="UTC")])
    panels = SearchTrendProvider(
        "us.stock", keywords=["HBM"], store=store, dates=dates, codes=["AAPL"]
    ).panels("us.stock")
    assert set(panels) == {"search_saturation"}
    assert panels["search_saturation"].empty


# ---- data contract -------------------------------------------------------------


def test_contract_declares_pit_and_snapshot_semantics() -> None:
    from quant.data.contract import load_contract, validate_contract
    from quant.data.quality import Severity

    contract = load_contract(
        Path(__file__).resolve().parents[2] / "config" / "data_contracts" / "us_search_trends.yaml"
    )
    assert contract.id == "us.search_trends"
    assert contract.pit is True
    assert contract.stage == "raw"
    assert "as_of" in contract.notes and "lookahead" in contract.notes.lower()

    dates = pd.date_range("2024-01-01", periods=60, freq="D")
    rows = pd.concat(
        [
            _snap("HBM", [d.strftime("%Y-%m-%d")], [float(i)], "2024-04-01")
            for i, d in enumerate(dates)
        ],
        ignore_index=True,
    )
    verdict = validate_contract(contract, rows[RECORD_COLS], check_coverage_start=False)
    assert verdict.verdict is Severity.OK
