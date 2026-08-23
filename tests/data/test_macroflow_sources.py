"""macroflow data axis (spec 2026-08-23) — hermetic parser + catalog + PIT-lag tests."""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd

from quant.data.macro.base import MACRO_COLS
from quant.data.macro.catalog import SERIES, ids_by_group, macroflow_ids, pub_lags
from quant.data.macro.ingest import macro_pit_panel
from quant.data.macro.sources.dbnomics_src import DBnomicsSource, parse_dbnomics_payload
from quant.data.macro.sources.defillama_src import (
    DefiLlamaStablecoinSource,
    parse_stablecoin_chart,
)
from quant.data.macro.sources.okx_stat_src import OKXContractStatSource, parse_okx_oi_volume
from quant.data.macro.sources.polymarket_src import PolymarketFedSource, cut_probability

_T0 = datetime(2020, 1, 1, tzinfo=UTC)
_T1 = datetime(2030, 1, 1, tzinfo=UTC)


# --- catalog ---------------------------------------------------------------------------


def test_macroflow_ids_are_in_catalog_with_vendor_and_group() -> None:
    ids = macroflow_ids()
    assert len(ids) >= 30
    for sid in ids:
        spec = SERIES[sid]
        assert spec.group, sid
        vendors = [
            spec.fred,
            spec.dbnomics,
            spec.defillama,
            spec.okx_stat,
            spec.polymarket,
            spec.yahoo,
            spec.eastmoney,
        ]
        assert any(vendors), f"{sid} has no vendor address"


def test_monthly_money_supply_carries_a_real_publication_lag() -> None:
    """The whole point of the axis: M2 is not knowable one business day after month start."""
    for sid in ids_by_group("money"):
        assert SERIES[sid].freq == "M"
        assert SERIES[sid].pub_lag_bdays >= 15, sid
    assert pub_lags(["SOFR"]) == {"SOFR": 1}
    assert pub_lags(["M2_US", "NOPE"]) == {"M2_US": 20}


def test_legacy_series_unchanged_by_new_fields() -> None:
    assert SERIES["VIX"].pub_lag_bdays == 1
    assert SERIES["VIX"].freq == "D"
    assert SERIES["VIX"].dbnomics is None


# --- per-column PIT lag ------------------------------------------------------------------


def test_macro_pit_panel_applies_per_column_lags() -> None:
    idx = pd.to_datetime(["2024-01-01", "2024-02-01"], utc=True)
    wide = pd.DataFrame({"M2_US": [1.0, 2.0], "SOFR": [5.0, 5.1]}, index=idx)
    dates = pd.bdate_range("2024-01-01", "2024-03-15", tz="UTC")
    out = macro_pit_panel(wide, dates, lags=pub_lags(["M2_US", "SOFR"]))
    assert list(out.columns) == ["M2_US", "SOFR"]
    assert out.loc["2024-01-02", "SOFR"] == 5.0
    assert pd.isna(out.loc["2024-01-02", "M2_US"])
    assert out["M2_US"].first_valid_index() == pd.Timestamp("2024-01-29", tz="UTC")
    assert out.loc["2024-03-01", "M2_US"] == 2.0


def test_macro_pit_panel_without_lags_is_unchanged() -> None:
    idx = pd.to_datetime(["2024-01-01", "2024-01-02"], utc=True)
    wide = pd.DataFrame({"A": [1.0, 2.0]}, index=idx)
    dates = pd.bdate_range("2024-01-01", "2024-01-05", tz="UTC")
    out = macro_pit_panel(wide, dates)
    assert out["A"].tolist()[:3] == [float("nan"), 1.0, 2.0] or pd.isna(out["A"].iloc[0])
    assert out["A"].iloc[1] == 1.0 and out["A"].iloc[2] == 2.0


# --- parsers -----------------------------------------------------------------------------


def test_dbnomics_parser_monthly_periods_and_na() -> None:
    payload = {
        "series": {
            "docs": [{"period": ["2025-11", "2025-12", "2026-01"], "value": [1.0, "NA", 3.0]}]
        }
    }
    out = parse_dbnomics_payload(payload, "M2_EA")
    assert list(out.columns) == MACRO_COLS
    assert out["value"].tolist() == [1.0, 3.0]
    assert out["date"].iloc[0] == pd.Timestamp("2025-11-01", tz="UTC")
    assert parse_dbnomics_payload({}, "M2_EA").empty


def test_defillama_parser_uses_usd_bucket_and_normalizes_day() -> None:
    rows = [
        {"date": "1700000000", "totalCirculatingUSD": {"peggedUSD": 100.0}},
        {"date": "1700086400", "totalCirculatingUSD": {"peggedUSD": 101.5}},
        {"date": "bad"},
    ]
    out = parse_stablecoin_chart(rows, "STABLECOIN_MCAP")
    assert len(out) == 2
    assert out["date"].dt.hour.eq(0).all()
    assert out["value"].iloc[-1] == 101.5


def test_okx_parser_selects_field() -> None:
    rows = [["1755000000000", "10.0", "20.0"], ["1754913600000", "11.0", "21.0"]]
    oi = parse_okx_oi_volume(rows, "OKX_BTC_OI_USD", "oi")
    vol = parse_okx_oi_volume(rows, "OKX_BTC_CVOL_USD", "vol")
    assert oi["value"].tolist() == [11.0, 10.0]  # sorted ascending by date
    assert vol["value"].tolist() == [21.0, 20.0]


def test_polymarket_stitch_uses_next_meeting_and_sums_cut_buckets() -> None:
    def hist(days: list[str], prices: list[float]) -> pd.DataFrame:
        return pd.DataFrame({"ts": pd.to_datetime(days, utc=True), "price": prices})

    events = [
        {
            "slug": "fed-decision-in-march",
            "endDate": "2026-03-18T00:00:00Z",
            "markets": [
                {"groupItemTitle": "25 bps decrease", "clobTokenIds": '["A", "A2"]'},
                {"groupItemTitle": "50+ bps decrease", "clobTokenIds": ["B", "B2"]},
                {"groupItemTitle": "No change", "clobTokenIds": ["C", "C2"]},
            ],
        },
        {
            "slug": "fed-decision-in-april",
            "endDate": "2026-04-29T00:00:00Z",
            "markets": [{"groupItemTitle": "25 bps decrease", "clobTokenIds": ["D", "D2"]}],
        },
    ]
    histories = {
        "A": hist(["2026-03-01", "2026-03-02", "2026-03-18"], [0.2, 0.3, 1.0]),
        "B": hist(["2026-03-01", "2026-03-02"], [0.05, 0.05]),
        "C": hist(["2026-03-01"], [0.7]),
        "D": hist(["2026-03-01", "2026-03-20"], [0.1, 0.4]),
    }
    out = cut_probability(events, histories).set_index("date")["value"]
    assert out.loc["2026-03-01"] == 0.25  # March is next: 0.2 + 0.05, not April's 0.1
    assert out.loc["2026-03-02"] == 0.35
    assert out.loc["2026-03-20"] == 0.4  # March resolved → April is next
    assert "2026-03-18" not in out.index.strftime("%Y-%m-%d")  # end date excluded


# --- sources skip ids they do not own (no network) ---------------------------------------


def test_sources_skip_foreign_ids_without_network() -> None:
    for src in (
        DBnomicsSource(),
        DefiLlamaStablecoinSource(),
        OKXContractStatSource(),
        PolymarketFedSource(),
    ):
        assert src.fetch(["VIX", "NOT_A_SERIES"], _T0, _T1).empty


def test_eastmoney_parser_maps_report_columns() -> None:
    from quant.data.macro.sources.eastmoney_src import parse_currency_supply

    rows = [
        {"REPORT_DATE": "2008-01-01 00:00:00", "BASIC_CURRENCY": 417846.17, "CURRENCY": 1.0},
        {"REPORT_DATE": "2008-02-01 00:00:00", "BASIC_CURRENCY": None, "CURRENCY": 2.0},
    ]
    m2 = parse_currency_supply(rows, "M2_CN", "BASIC_CURRENCY")
    m1 = parse_currency_supply(rows, "M1_CN", "CURRENCY")
    assert len(m2) == 1 and m2["value"].iloc[0] == 417846.17
    assert m1["value"].tolist() == [1.0, 2.0]
    assert m2["date"].iloc[0] == pd.Timestamp("2008-01-01", tz="UTC")
    assert SERIES["M2_CN"].eastmoney == "currency_supply:BASIC_CURRENCY"
