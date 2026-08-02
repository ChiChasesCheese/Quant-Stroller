"""Keyless FRED CSV adapter (qs-dny3) — hermetic, no network."""

from __future__ import annotations

from datetime import UTC, datetime

from quant.data.macro.base import MACRO_COLS
from quant.data.macro.catalog import SERIES
from quant.data.macro.sources.fred_csv_src import FredCsvMacroSource, parse_fred_csv

_CSV = "DATE,IR3TIB01MXM156N\n2020-01-01,7.5\n2020-02-01,.\n2020-03-01,6.9\n"


def test_parse_drops_fred_missing_marker_never_zero_fills() -> None:
    """A '.' means the observation does not exist. Zero would be a rate of 0%."""
    out = parse_fred_csv(_CSV, "SR_MXN")
    assert list(out.columns) == MACRO_COLS
    assert len(out) == 2
    assert out["value"].tolist() == [7.5, 6.9]
    assert (out["series_id"] == "SR_MXN").all()
    assert out["date"].dt.tz is not None


def test_parse_empty_and_headerless_are_empty_not_error() -> None:
    assert parse_fred_csv("", "SR_MXN").empty
    assert parse_fred_csv("DATE\n", "SR_MXN").empty


def test_source_skips_ids_it_does_not_own() -> None:
    """Unmapped ids are a gap for a composite source to fill, not an error."""
    src = FredCsvMacroSource()
    out = src.fetch(
        ["NOT_A_SERIES"], datetime(2020, 1, 1, tzinfo=UTC), datetime(2021, 1, 1, tzinfo=UTC)
    )
    assert out.empty


def test_every_short_rate_currency_has_a_fred_mapping() -> None:
    """The carry universe is defined by these ids; a missing mapping is a silent hole."""
    short_rates = {k for k in SERIES if k.startswith("SR_")}
    assert len(short_rates) == 15
    assert all(SERIES[k].fred for k in short_rates)
    assert "SR_USD" in short_rates  # the base leg of every differential
    # TRY is deliberately absent: its FRED series ends 2008-04. Excluding a currency for
    # data availability must happen before any return is computed (see DESIGN.md §4).
    assert "SR_TRY" not in short_rates


def test_short_rates_are_quoted_in_percent() -> None:
    assert all(SERIES[k].kind == "rate" for k in SERIES if k.startswith("SR_"))
