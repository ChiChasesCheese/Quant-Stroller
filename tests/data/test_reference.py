"""quant.data.reference — the committed US static shares/GICS table -> (shares, sector_map)."""

from __future__ import annotations

import pandas as pd
import pytest

from quant.data.reference import us_static_reference


def _write_ref(tmp_path, rows: list[tuple[str, object, object]]):  # type: ignore[no-untyped-def]
    p = tmp_path / "us_static_shares_gics.csv"
    pd.DataFrame(rows, columns=["ticker", "shares_outstanding", "sector"]).to_csv(p, index=False)
    return p


def test_returns_shares_series_and_sector_map(tmp_path) -> None:  # type: ignore[no-untyped-def]
    path = _write_ref(
        tmp_path,
        [("AAPL", 1.5e10, "Technology"), ("XOM", 4.1e9, "Energy")],
    )
    shares, sector_map = us_static_reference(["AAPL", "XOM"], path=path)
    assert shares["AAPL"] == pytest.approx(1.5e10)
    assert sector_map == {"AAPL": "Technology", "XOM": "Energy"}


def test_missing_name_shares_are_dropped_not_guessed(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # a delisted name Yahoo purged -> NaN shares, empty sector: dropped from both, never faked
    path = _write_ref(
        tmp_path,
        [("AAPL", 1.5e10, "Technology"), ("LEH", float("nan"), None)],
    )
    shares, sector_map = us_static_reference(["AAPL", "LEH"], path=path)
    assert "LEH" not in shares.dropna().index
    assert "LEH" not in sector_map
    assert "AAPL" in shares.index and "AAPL" in sector_map


def test_restricts_to_requested_tickers(tmp_path) -> None:  # type: ignore[no-untyped-def]
    path = _write_ref(
        tmp_path,
        [("AAPL", 1e10, "Technology"), ("MSFT", 7e9, "Technology"), ("XOM", 4e9, "Energy")],
    )
    shares, sector_map = us_static_reference(["AAPL", "XOM"], path=path)
    assert set(shares.index) == {"AAPL", "XOM"}
    assert set(sector_map) == {"AAPL", "XOM"}


def test_committed_table_loads_for_baseline_names() -> None:
    # smoke: the real committed table resolves common large caps (shares finite, sector present)
    shares, sector_map = us_static_reference(["AAPL", "MSFT", "XOM"])
    assert shares.notna().all()
    assert set(sector_map) >= {"AAPL", "MSFT", "XOM"}


def test_missing_table_path_returns_empty_not_error(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # absent reference file → honest empty (NaN size / no sectors downstream), never invent shares
    shares, sector_map = us_static_reference(["AAPL"], path=tmp_path / "does_not_exist.csv")
    assert shares.empty
    assert sector_map == {}
