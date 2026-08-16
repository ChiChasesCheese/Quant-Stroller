"""US IPO calendar axis — parser / classifier / store / PIT spec.

Synthetic data only, zero network. The vendor payload is devalue-encoded (a flat array
whose composites reference members by index), a delisted issuer is printed with a leading
``=`` on its ticker, and the bars that pair with this calendar omit the listing day itself
— so event age 1 is the first bar AFTER ``ipo_date``. The two traps this axis exists to
survive are ticker REUSE (``CYT`` = Cytec 2005-2015, then Cyteir 2021) and blank-check
contamination (the 2020-21 calendar is majority SPAC); both are pinned below.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from quant.data.ipo.base import RECORD_COLS, is_spac
from quant.data.ipo.pit import (
    PIT_COLS,
    cohort_close,
    event_age,
    first_bar_matches_listing,
    listing_intensity,
    listings,
)
from quant.data.ipo.source import FIRST_YEAR, StockAnalysisIPOSource, parse_ipo_payload
from quant.data.ipo.store import IPOCalendarStore

# ---- a synthetic devalue payload -------------------------------------------------


def _payload(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Encode rows the way SvelteKit's devalue does: a flat array of index references.

    Index 0 is the root; every dict maps its keys to indices of their values. Mirrors the
    real page closely enough that a layout change breaks the parser here first.
    """
    flat: list[Any] = [None, None]  # 0 = root dict (patched below), 1 = the rows list
    row_indices: list[int] = []
    for row in rows:
        keys: dict[str, int] = {}
        for key, value in row.items():
            flat.append(value)
            keys[key] = len(flat) - 1
        flat.append(keys)
        row_indices.append(len(flat) - 1)
    flat[1] = row_indices
    flat.append(2401)  # a scalar sibling, like the page's resultsCount
    flat[0] = {"data": 1, "resultsCount": len(flat) - 1}
    return {"nodes": [{"type": "data", "data": [{"session": 1}, None]}, {"data": flat}]}


def _row(symbol: str, name: str, date: str, price: float | None = 17.0) -> dict[str, Any]:
    return {"s": symbol, "n": name, "ipoDate": date, "ipoPrice": price}


# ---- parser ----------------------------------------------------------------------


def test_parse_normalizes_a_listing_row() -> None:
    out = parse_ipo_payload(_payload([_row("ARM", "Arm Holdings plc", "2023-09-14", 51.0)]))

    assert list(out.columns) == RECORD_COLS
    assert len(out) == 1
    got = out.iloc[0]
    assert got["symbol"] == "ARM"
    assert got["company"] == "Arm Holdings plc"
    assert got["ipo_date"] == pd.Timestamp("2023-09-14", tz="UTC")
    assert got["offer_price"] == 51.0
    assert bool(got["delisted"]) is False
    assert got["vendor"] == "stockanalysis"


def test_parse_strips_the_delisted_marker_into_its_own_column() -> None:
    """``=WKME`` means "no longer listed" — the marker must not survive on the ticker,
    or the row stops joining to any bars source and the dead names vanish again."""
    out = parse_ipo_payload(_payload([_row("=WKME", "WalkMe Ltd.", "2021-06-16")]))

    assert out.loc[0, "symbol"] == "WKME"
    assert bool(out.loc[0, "delisted"]) is True


def test_parse_drops_rows_that_cannot_be_placed_in_time_or_joined() -> None:
    out = parse_ipo_payload(
        _payload(
            [
                _row("", "No Ticker Inc.", "2021-06-16"),
                _row("GOOD", "Real Corp", "2021-06-16"),
                _row("NODATE", "No Date Inc.", ""),
            ]
        )
    )

    assert out["symbol"].tolist() == ["GOOD"]


def test_parse_empty_page_is_empty_frame_not_an_error() -> None:
    """Pagination stops on the empty page; a pre-2019 stub takes the same path."""
    out = parse_ipo_payload({"nodes": []})

    assert out.empty
    assert list(out.columns) == RECORD_COLS


def test_fetch_year_refuses_years_the_vendor_does_not_serve() -> None:
    with pytest.raises(ValueError, match=str(FIRST_YEAR)):
        StockAnalysisIPOSource().fetch_year(FIRST_YEAR - 1)


# ---- SPAC classification ---------------------------------------------------------


def test_is_spac_fires_on_the_ten_dollar_trust_price_alone() -> None:
    """~40% of blank-check listings carry no "Acquisition" in the name (Churchill Capital
    Corp X, Colicity, "two"), so a name-only rule leaks hundreds of $10 shells."""
    company = pd.Series(["Churchill Capital Corp X", "Colicity, Inc.", "two"])
    offer = pd.Series([10.0, 10.0, 10.0])

    assert is_spac(company, offer).tolist() == [True, True, True]


def test_is_spac_leaves_operating_companies_priced_off_ten_alone() -> None:
    company = pd.Series(["Arm Holdings plc", "Rivian Automotive, Inc.", "Reddit, Inc."])
    offer = pd.Series([51.0, 78.0, 34.0])

    assert is_spac(company, offer).tolist() == [False, False, False]


def test_is_spac_needs_the_shell_name_at_twenty_dollars() -> None:
    company = pd.Series(["Big Shell Acquisition Corp.", "Serious Operating Co."])
    offer = pd.Series([20.0, 20.0])

    assert is_spac(company, offer).tolist() == [True, False]


def test_is_spac_survives_a_missing_offer_price() -> None:
    """Direct listings carry no offer price; NaN must read False, not propagate."""
    out = is_spac(pd.Series(["Spotify Technology S.A."]), pd.Series([float("nan")]))

    assert out.tolist() == [False]
    assert out.dtype == bool


# ---- PIT selectors ---------------------------------------------------------------


def _records() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "symbol": ["ARM", "CCCX", "WKME"],
            "company": ["Arm Holdings plc", "Churchill Capital Corp X", "WalkMe Ltd."],
            "ipo_date": pd.to_datetime(["2023-09-14", "2025-05-14", "2021-06-16"], utc=True),
            "offer_price": [51.0, 10.0, 31.0],
            "delisted": [False, False, True],
            "vendor": "stockanalysis",
        }
    )


def test_listings_returns_pit_columns_only_so_delisted_cannot_leak() -> None:
    """``delisted`` describes the vendor's snapshot today — forward-looking on every
    historical date. The selector is the seam that keeps it out of signal code."""
    out = listings(_records())

    assert list(out.columns) == PIT_COLS
    assert "delisted" not in out.columns


def test_listings_excludes_blank_check_shells_by_default() -> None:
    assert listings(_records())["symbol"].tolist() == ["WKME", "ARM"]
    assert set(listings(_records(), exclude_spacs=False)["symbol"]) == {"ARM", "CCCX", "WKME"}


def test_event_age_counts_trading_bars_and_starts_after_the_listing_date() -> None:
    """Age 1 is the first panel date STRICTLY after ipo_date: the paired bars vendor
    omits the listing day, and anchoring on the calendar (not on the first non-null
    price) is what stops a sliced window from calling an old stock "one day old"."""
    index = pd.DatetimeIndex(pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04"], utc=True))
    ipo = pd.Series(pd.to_datetime(["2024-01-02"], utc=True), index=["AAA"])

    age = event_age(index, ipo)["AAA"]

    assert pd.isna(age.iloc[0])  # the listing date itself is not age 0 or age 1
    assert age.iloc[1] == 1.0
    assert age.iloc[2] == 2.0


def test_event_age_is_nan_before_the_listing() -> None:
    index = pd.DatetimeIndex(pd.to_datetime(["2023-12-29", "2024-01-02"], utc=True))
    ipo = pd.Series(pd.to_datetime(["2024-01-02"], utc=True), index=["AAA"])

    assert event_age(index, ipo)["AAA"].isna().all()


def _panel(dates: list[str], columns: dict[str, list[float | None]]) -> pd.DataFrame:
    return pd.DataFrame(columns, index=pd.DatetimeIndex(pd.to_datetime(dates, utc=True)))


def test_identity_guard_rejects_a_series_that_predates_the_listing() -> None:
    """The CYT trap: the ticker's history belongs to the PREVIOUS holder (Cytec
    2005-2015), not to the 2021 issuer whose listing we meant to study."""
    close = _panel(["2021-06-17", "2021-06-18"], {"CYT": [12.0, 12.5]})
    ipo = pd.Series(pd.to_datetime(["2021-06-16"], utc=True), index=["CYT"])
    assert bool(first_bar_matches_listing(close, ipo).loc["CYT"]) is True

    stale = _panel(["2005-12-16", "2021-06-17"], {"CYT": [40.0, 12.0]})
    assert bool(first_bar_matches_listing(stale, ipo).loc["CYT"]) is False


def test_identity_guard_rejects_a_series_that_starts_long_after_the_listing() -> None:
    """The TRON trap: the ticker was reused by a LATER issuer."""
    close = _panel(["2023-08-16", "2023-08-17"], {"TRON": [9.0, 9.4]})
    ipo = pd.Series(pd.to_datetime(["2021-06-17"], utc=True), index=["TRON"])

    assert bool(first_bar_matches_listing(close, ipo).loc["TRON"]) is False


def test_identity_guard_allows_a_weekend_gap_between_pricing_and_first_bar() -> None:
    """A Friday listing whose first vendor bar is the following Monday is 3 days out."""
    close = _panel(["2021-06-21", "2021-06-22"], {"IPSC": [20.0, 19.0]})
    ipo = pd.Series(pd.to_datetime(["2021-06-18"], utc=True), index=["IPSC"])

    assert bool(first_bar_matches_listing(close, ipo).loc["IPSC"]) is True


def test_cohort_close_masks_outside_the_age_window_and_drops_guard_failures() -> None:
    dates = ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]
    close = _panel(dates, {"NEW": [None, 10.0, 11.0, 12.0], "OLD": [5.0, 5.1, 5.2, 5.3]})
    ipo = pd.Series(pd.to_datetime(["2024-01-02", "2024-01-02"], utc=True), index=["NEW", "OLD"])

    out = cohort_close(close, ipo, max_age=2)

    # OLD's series starts ON the listing date it claims → a different issuer → dropped.
    assert list(out.columns) == ["NEW"]
    assert pd.isna(out["NEW"].iloc[0])  # listing date: no age
    assert out["NEW"].iloc[1] == 10.0  # age 1
    assert out["NEW"].iloc[2] == 11.0  # age 2
    assert pd.isna(out["NEW"].iloc[3])  # age 3 > max_age


def test_listing_intensity_counts_strictly_before_t() -> None:
    """A company that lists on t was not countable by a trader at t's close — the same
    death line the EDGAR issuance axis uses."""
    index = pd.DatetimeIndex(pd.to_datetime(["2024-03-01", "2024-03-02"], utc=True))
    ipo = pd.Series(pd.to_datetime(["2024-03-01", "2024-02-20"], utc=True), index=["A", "B"])

    out = listing_intensity(ipo, index, window_days=90)

    assert out.iloc[0] == 1.0  # only B; A lists today
    assert out.iloc[1] == 2.0


# ---- store -----------------------------------------------------------------------


def test_store_write_is_idempotent_on_symbol_and_date(tmp_path: Path) -> None:
    store = IPOCalendarStore(root=tmp_path)
    store.write(_records())
    store.write(_records())

    assert len(store.read()) == 3
    assert store.years() == [2021, 2023, 2025]


def test_store_keeps_both_issuers_that_shared_a_ticker(tmp_path: Path) -> None:
    """The natural key is (symbol, ipo_date): collapsing on ticker alone would delete
    one of the two listing events a reused ticker carries."""
    reused = pd.DataFrame(
        {
            "symbol": ["CYT", "CYT"],
            "company": ["Cytec Industries", "Cyteir Therapeutics"],
            "ipo_date": pd.to_datetime(["2005-12-16", "2021-06-16"], utc=True),
            "offer_price": [20.0, 17.0],
            "delisted": [True, True],
            "vendor": "stockanalysis",
        }
    )
    store = IPOCalendarStore(root=tmp_path)
    store.write(reused)

    assert len(store.read()) == 2


def test_store_read_of_a_missing_file_is_an_empty_typed_frame(tmp_path: Path) -> None:
    out = IPOCalendarStore(root=tmp_path).read()

    assert out.empty
    assert list(out.columns) == RECORD_COLS
