"""Hermetic tests for market structure-ratio parsers + MacroSources (qs-hcm)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pandas as pd
import pytest

from quant.data.macro.base import MACRO_COLS
from quant.data.macro.catalog import SERIES
from quant.data.macro.sources import cboe_volume_src, cme_volume_src, okx_structure_src
from quant.data.macro.sources.cboe_volume_src import CBOEVolumeSource
from quant.data.macro.sources.cme_volume_src import CMEVolumeSource
from quant.data.macro.sources.okx_structure_src import OKXStructureSource
from quant.data.macro.sources.structure_ratio_src import USStructureRatioSource
from quant.data.macro.structure import (
    extreme_structure_drift,
    monthly_sum,
    parse_cboe_daily_options,
    parse_cboe_totalpc,
    parse_cme_volume_csv,
    parse_okx_candles,
    structure_ratio,
)

_TOTALPC = """\
disclaimer line,,,,
, PRODUCT: TOTAL,,EXCHANGE: Cboe,
DATE,CALLS,PUTS,TOTAL,P/C Ratio
01/02/2020,100,80,180,0.80
01/03/2020,120,90,210,0.75
02/03/2020,200,100,300,0.50
"""

_CME_CSV = """\
date,product,volume
2020-01-02,ES,1000000
2020-01-03,ES,1100000
2020-02-03,ES,900000
"""

_OKX_SPOT = {
    "code": "0",
    "data": [
        # ts, o,h,l,c, vol, volCcy, volCcyQuote, confirm
        ["1577836800000", "1", "1", "1", "1", "10", "10", "1000", "1"],  # 2020-01
        ["1580515200000", "1", "1", "1", "1", "20", "20", "2000", "1"],  # 2020-02
    ],
}
_OKX_SWAP = {
    "code": "0",
    "data": [
        ["1577836800000", "1", "1", "1", "1", "100", "1", "5000", "1"],
        ["1580515200000", "1", "1", "1", "1", "200", "2", "8000", "1"],
    ],
}


def test_catalog_has_structure_ratio_ids() -> None:
    for sid in (
        "PCR_TOTAL",
        "CBOE_OPT_VOL",
        "CME_ES_VOL",
        "US_DERIV_SPOT_VOL_RATIO",
        "CRYPTO_PERP_SPOT_VOL_RATIO",
    ):
        assert sid in SERIES, sid
        assert SERIES[sid].structure is not None


def test_parse_cboe_totalpc_skips_disclaimer() -> None:
    df = parse_cboe_totalpc(_TOTALPC)
    assert list(df.columns) == ["date", "calls", "puts", "total", "pc_ratio"]
    assert len(df) == 3
    assert df["total"].tolist() == [180.0, 210.0, 300.0]
    assert df["pc_ratio"].tolist() == [0.80, 0.75, 0.50]
    assert df["date"].dt.tz is not None


def test_parse_cboe_daily_options_extracts_volume_and_pcr() -> None:
    payload = {
        "ratios": [{"name": "TOTAL PUT/CALL RATIO", "value": "0.81"}],
        "SUM OF ALL PRODUCTS": [
            {"name": "VOLUME", "call": 100, "put": 80, "total": 180},
        ],
    }
    row = parse_cboe_daily_options(payload, as_of="2020-01-02")
    assert row["total"] == 180.0
    assert row["pc_ratio"] == pytest.approx(0.81)
    assert row["date"] == pd.Timestamp("2020-01-02", tz="UTC")


def test_parse_cme_volume_csv() -> None:
    df = parse_cme_volume_csv(_CME_CSV, product="ES")
    assert df["volume"].tolist() == [1_000_000.0, 1_100_000.0, 900_000.0]
    assert df["date"].dt.tz is not None


def test_parse_okx_candles_quote_volume() -> None:
    df = parse_okx_candles(_OKX_SPOT)
    assert df["quote_volume"].tolist() == [1000.0, 2000.0]
    assert df["date"].dt.tz is not None


def test_monthly_sum_and_structure_ratio() -> None:
    idx = pd.to_datetime(["2020-01-02", "2020-01-03", "2020-02-03"], utc=True)
    deriv = pd.Series([100.0, 50.0, 200.0], index=idx)
    spot = pd.Series([10.0, 10.0, 20.0], index=idx)
    m_d = monthly_sum(deriv)
    m_s = monthly_sum(spot)
    ratio = structure_ratio(m_d, m_s)
    assert ratio.loc[pd.Timestamp("2020-01-31", tz="UTC")] == pytest.approx(7.5)  # 150/20
    assert ratio.loc[pd.Timestamp("2020-02-29", tz="UTC")] == pytest.approx(10.0)  # 200/20


def test_extreme_structure_drift_is_causal() -> None:
    # 24 calm months then a spike — only the spike flags.
    idx = pd.date_range("2018-01-31", periods=26, freq="ME", tz="UTC")
    s = pd.Series(1.0, index=idx)
    s.iloc[-1] = 50.0
    flags = extreme_structure_drift(s, window=12, z_threshold=3.0)
    assert not bool(flags.iloc[-2])
    assert bool(flags.iloc[-1])


def test_cboe_volume_source_serves_pcr_and_opt_vol(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cboe_volume_src, "_get_text", lambda url, timeout=20.0: _TOTALPC)
    src = CBOEVolumeSource()
    df = src.fetch(
        ["PCR_TOTAL", "CBOE_OPT_VOL", "SPX"],
        datetime(2020, 1, 1, tzinfo=UTC),
        datetime(2020, 1, 31, tzinfo=UTC),
    )
    assert set(df["series_id"]) == {"PCR_TOTAL", "CBOE_OPT_VOL"}
    assert list(df.columns) == MACRO_COLS
    pcr = df[df["series_id"] == "PCR_TOTAL"]["value"].tolist()
    assert pcr == [0.80, 0.75]


def test_cme_volume_source_fixture_and_http_degrade(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cme_volume_src, "_get_text", lambda url, timeout=20.0: _CME_CSV)
    df = CMEVolumeSource().fetch(
        ["CME_ES_VOL"],
        datetime(2020, 1, 1, tzinfo=UTC),
        datetime(2020, 2, 28, tzinfo=UTC),
    )
    assert len(df) == 3
    assert (df["series_id"] == "CME_ES_VOL").all()

    monkeypatch.setattr(cme_volume_src, "_get_text", lambda url, timeout=20.0: "")
    empty = CMEVolumeSource().fetch(
        ["CME_ES_VOL"],
        datetime(2020, 1, 1, tzinfo=UTC),
        datetime(2020, 2, 1, tzinfo=UTC),
    )
    assert empty.empty


def test_okx_structure_source_perp_over_spot(monkeypatch: pytest.MonkeyPatch) -> None:
    def _get(url: str, **kwargs: Any) -> Any:
        class _R:
            status_code = 200

            def json(self) -> dict[str, Any]:
                return _OKX_SWAP if "SWAP" in url else _OKX_SPOT

        return _R()

    monkeypatch.setattr(okx_structure_src.requests, "get", _get)
    df = OKXStructureSource().fetch(
        ["CRYPTO_PERP_SPOT_VOL_RATIO"],
        datetime(2020, 1, 1, tzinfo=UTC),
        datetime(2020, 2, 29, tzinfo=UTC),
    )
    assert list(df.columns) == MACRO_COLS
    # Jan: 5000/1000=5, Feb: 8000/2000=4 — stored on month-end
    assert df["value"].tolist() == pytest.approx([5.0, 4.0])


def test_us_structure_ratio_source_monthly(monkeypatch: pytest.MonkeyPatch) -> None:
    # Inject legs: CBOE+CME daily volumes and SPY share volume.
    cboe = pd.Series(
        [100.0, 50.0, 200.0],
        index=pd.to_datetime(["2020-01-02", "2020-01-03", "2020-02-03"], utc=True),
    )
    cme = pd.Series(
        [10.0, 10.0, 20.0],
        index=pd.to_datetime(["2020-01-02", "2020-01-03", "2020-02-03"], utc=True),
    )
    spy = pd.Series(
        [10.0, 10.0, 20.0],
        index=pd.to_datetime(["2020-01-02", "2020-01-03", "2020-02-03"], utc=True),
    )
    src = USStructureRatioSource(
        cboe_opt_vol=lambda: cboe,
        cme_es_vol=lambda: cme,
        spy_volume=lambda: spy,
    )
    df = src.fetch(
        ["US_DERIV_SPOT_VOL_RATIO"],
        datetime(2020, 1, 1, tzinfo=UTC),
        datetime(2020, 2, 29, tzinfo=UTC),
    )
    # Jan: (150+20)/20 = 8.5; Feb: (200+20)/20 = 11.0
    assert df["value"].tolist() == pytest.approx([8.5, 11.0])


def test_unknown_structure_series_skipped_without_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(*a: Any, **k: Any) -> Any:
        raise AssertionError("no network")

    monkeypatch.setattr(cboe_volume_src, "_get_text", _boom)
    df = CBOEVolumeSource().fetch(
        ["SPX"], datetime(2020, 1, 1, tzinfo=UTC), datetime(2020, 2, 1, tzinfo=UTC)
    )
    assert df.empty
