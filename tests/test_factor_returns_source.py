"""Factor-return data family: store roundtrip, catalog, Ken French parser + adapter.

Network is never hit — the Ken French adapter is driven through a mocked
``requests`` returning an in-memory zip built to the library's real CSV shape."""

from __future__ import annotations

import io
import zipfile
from datetime import UTC, datetime
from unittest.mock import Mock, patch

import pandas as pd
import pytest

from quant.data.factors.base import FACTOR_COLS
from quant.data.factors.catalog import FF4_FACTORS, get_factor
from quant.data.factors.ingest import factor_panel, load_factors
from quant.data.factors.sources.ken_french_src import KenFrenchSource, parse_ken_french_csv
from quant.data.factors.store import FactorReturnStore

# A faithful miniature of the F-F 5-factor CSV: free-text header, the monthly
# table, then a blank line and the annual table (which the parser must ignore).
_FF5_CSV = """This file was created using the CRSP database.

,Mkt-RF,SMB,HML,RMW,CMA,RF
196507,    1.23,   -0.48,   -0.81,    0.64,   -1.15,    0.31
196508,   -2.34,    0.50,    1.10,   -0.20,    0.40,    0.31

  Annual Factors: January-December

,Mkt-RF,SMB,HML,RMW,CMA,RF
1965,   12.30,   -4.80,   -8.10,    6.40,  -11.50,    3.70
"""


def _zip_bytes(member: str, text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(member, text)
    return buf.getvalue()


def _mock_get(dataset_text: dict[str, str]):  # type: ignore[no-untyped-def]
    def _get(url: str, **_: object) -> Mock:
        stem = url.rsplit("/", 1)[-1].removesuffix("_CSV.zip")
        m = Mock()
        m.status_code = 200
        m.content = _zip_bytes(f"{stem}.csv", dataset_text[stem])
        m.raise_for_status = Mock()
        return m

    return _get


# ---- parser -----------------------------------------------------------------


def test_parser_reads_monthly_block_ignores_annual() -> None:
    wide = parse_ken_french_csv(_FF5_CSV)
    assert list(wide.columns) == ["Mkt-RF", "SMB", "HML", "RMW", "CMA", "RF"]
    # two monthly rows only — the annual "1965" row must not leak in
    assert len(wide) == 2
    assert wide.index[0] == pd.Timestamp("1965-07-31", tz="UTC")  # stamped at month end
    assert wide["HML"].tolist() == [-0.81, 1.10]


# ---- Ken French adapter -----------------------------------------------------


def test_source_returns_decimal_returns_month_end_utc() -> None:
    with patch(
        "quant.data.factors.sources.ken_french_src.requests.get",
        side_effect=_mock_get({"F-F_Research_Data_5_Factors_2x3": _FF5_CSV}),
    ):
        df = KenFrenchSource().fetch(
            ["HML", "SMB"], datetime(1965, 1, 1, tzinfo=UTC), datetime(2022, 12, 31, tzinfo=UTC)
        )
    assert list(df.columns) == FACTOR_COLS
    hml = df[df["factor_id"] == "HML"].set_index("date")["ret"]
    assert hml.loc["1965-07-31"] == pytest.approx(-0.0081)  # percent -> decimal
    assert df["date"].dt.tz is not None


def test_source_groups_ids_by_dataset_one_download_each() -> None:
    getter = Mock(side_effect=_mock_get({"F-F_Research_Data_5_Factors_2x3": _FF5_CSV}))
    with patch("quant.data.factors.sources.ken_french_src.requests.get", getter):
        KenFrenchSource().fetch(
            list(FF4_FACTORS), datetime(1965, 1, 1, tzinfo=UTC), datetime(1966, 1, 1, tzinfo=UTC)
        )
    # all four FF factors live in one dataset -> exactly one zip pull
    assert getter.call_count == 1


def test_source_skips_missing_sentinels() -> None:
    csv = _FF5_CSV.replace("    1.23", " -99.99")  # first Mkt-RF is a KF missing sentinel
    with patch(
        "quant.data.factors.sources.ken_french_src.requests.get",
        side_effect=_mock_get({"F-F_Research_Data_5_Factors_2x3": csv}),
    ):
        df = KenFrenchSource().fetch(
            ["MKT"], datetime(1965, 1, 1, tzinfo=UTC), datetime(1966, 1, 1, tzinfo=UTC)
        )
    assert df["date"].dt.strftime("%Y%m").tolist() == ["196508"]  # sentinel month dropped


# ---- store ------------------------------------------------------------------


def _long(fid: str, dates: list[str], rets: list[float]) -> pd.DataFrame:
    return pd.DataFrame({"factor_id": fid, "date": pd.to_datetime(dates, utc=True), "ret": rets})[
        FACTOR_COLS
    ]


def test_store_roundtrip_and_dedup(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = FactorReturnStore(root=tmp_path)
    store.write(_long("HML", ["1965-07-31", "1965-08-31"], [-0.008, 0.011]))
    store.write(_long("HML", ["1965-08-31", "1965-09-30"], [0.099, 0.02]))  # 08 re-stated
    df = store.read(["HML"])
    assert list(df.columns) == FACTOR_COLS
    assert df["date"].dt.strftime("%Y%m").tolist() == ["196507", "196508", "196509"]
    assert df.set_index("date")["ret"].iloc[1] == 0.099  # last write wins
    assert df["date"].dt.tz is not None


def test_store_coverage(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = FactorReturnStore(root=tmp_path)
    assert store.coverage("HML") == (None, None)
    store.write(_long("HML", ["1965-07-31", "1966-01-31"], [0.01, 0.02]))
    lo, hi = store.coverage("HML")
    assert lo == pd.Timestamp("1965-07-31", tz="UTC")
    assert hi == pd.Timestamp("1966-01-31", tz="UTC")


# ---- cache-first ingest -----------------------------------------------------


def test_load_factors_is_cache_first(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = FactorReturnStore(root=tmp_path)
    getter = Mock(side_effect=_mock_get({"F-F_Research_Data_5_Factors_2x3": _FF5_CSV}))
    with patch("quant.data.factors.sources.ken_french_src.requests.get", getter):
        load_factors(
            ["HML"],
            datetime(1965, 1, 1, tzinfo=UTC),
            datetime(1966, 1, 1, tzinfo=UTC),
            store=store,
        )
        first = getter.call_count
        # identical window again -> served from the store envelope, no new download
        df = load_factors(
            ["HML"],
            datetime(1965, 1, 1, tzinfo=UTC),
            datetime(1966, 1, 1, tzinfo=UTC),
            store=store,
        )
    assert getter.call_count == first  # cache hit, no re-fetch
    assert not df.empty


def test_factor_panel_pivots_wide(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = FactorReturnStore(root=tmp_path)
    with patch(
        "quant.data.factors.sources.ken_french_src.requests.get",
        side_effect=_mock_get({"F-F_Research_Data_5_Factors_2x3": _FF5_CSV}),
    ):
        wide = factor_panel(
            ["HML", "SMB"],
            datetime(1965, 1, 1, tzinfo=UTC),
            datetime(1966, 1, 1, tzinfo=UTC),
            store=store,
        )
    assert list(wide.columns) == ["HML", "SMB"]
    assert wide.index.is_monotonic_increasing
    assert wide.shape == (2, 2)


def test_catalog_ff4_and_unknown() -> None:
    assert get_factor("HML").ken_french == ("F-F_Research_Data_5_Factors_2x3", "HML")
    assert set(FF4_FACTORS) == {"SMB", "HML", "RMW", "CMA"}
    with pytest.raises(KeyError):
        get_factor("NOPE")


# ---- Hi-Lo spread factors (deep-history high-dim book) ----------------------

_BEME_DECILE_CSV = """Portfolios formed on BE/ME.

,Lo 10,Dec 2,Hi 10
196507,    0.50,    0.80,    2.10
196508,   -1.00,    0.10,    0.40

  Annual

,Lo 10,Dec 2,Hi 10
1965,   6.00,   8.00,   20.00
"""


def test_spread_factor_is_hi_minus_lo() -> None:
    from quant.data.factors.catalog import SPREAD_FACTORS

    assert "BEME_HL" in SPREAD_FACTORS
    with patch(
        "quant.data.factors.sources.ken_french_src.requests.get",
        side_effect=_mock_get({"Portfolios_Formed_on_BE-ME": _BEME_DECILE_CSV}),
    ):
        df = KenFrenchSource().fetch(
            ["BEME_HL"], datetime(1965, 1, 1, tzinfo=UTC), datetime(2022, 12, 31, tzinfo=UTC)
        )
    ret = df.set_index("date")["ret"]
    # 196507: (Hi 2.10 - Lo 0.50)/100 = 0.016 ; 196508: (0.40 - -1.00)/100 = 0.014
    assert ret.loc["1965-07-31"] == pytest.approx(0.016)
    assert ret.loc["1965-08-31"] == pytest.approx(0.014)


def test_spread_factor_drops_month_with_missing_leg() -> None:
    csv = _BEME_DECILE_CSV.replace("    2.10", "  -99.99")  # Hi leg missing in 196507
    with patch(
        "quant.data.factors.sources.ken_french_src.requests.get",
        side_effect=_mock_get({"Portfolios_Formed_on_BE-ME": csv}),
    ):
        df = KenFrenchSource().fetch(
            ["BEME_HL"], datetime(1965, 1, 1, tzinfo=UTC), datetime(1966, 1, 1, tzinfo=UTC)
        )
    assert df["date"].dt.strftime("%Y%m").tolist() == ["196508"]  # sentinel month dropped
