"""Raw backend for long-history carry inputs (qs-2ytu.7) -- three vendor partitions: fred /
french / shiller.

Mirrors ``tests/data/test_index_carry.py``: raw uses files written as-is per vendor in a tmp
directory, all offline. Pins:

* DTB3 is a **discount** yield, converted by default to a bond-equivalent yield on the same
  basis as UST3M; all NaN when offline;
* from a French country file only the "local currency / full sample / monthly" block is read;
  total return minus price return = the month's dividend yield, converted month by month into
  an annualised credit, and converting back with ACT/365.25 recovers it exactly;
* in Shiller's float ``YYYY.MM`` dates, October is written ``YYYY.1``; D/P lands on the bar of
  the same month;
* ``indx_carry_convention(history=True)`` only fills days where the primary source is NaN,
  **never overwrites** a measured value, fills in declaration order, and states in source how
  much each filled; ``history=False`` is byte-identical to qs-kuuy.9.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quant.core.financing import year_fractions
from quant.data import raw_carry
from quant.data.index_carry import indx_carry_convention
from quant.data.raw_carry import (
    discount_to_bond_equivalent,
    dtb3_short_rate,
    french_country_dividend_credit,
    french_country_dividend_return,
    parse_french_country_market,
    parse_shiller_data,
    shiller_dividend_yield,
)

_IDX = pd.date_range("1980-01-02", "1981-12-31", freq="B", tz="UTC")


def _write_dtb3(root: Path, rows: list[tuple[str, str]]) -> None:
    d = root / "raw" / "fred"
    d.mkdir(parents=True, exist_ok=True)
    body = "\n".join(f"{a},{b}" for a, b in rows)
    (d / "DTB3.csv").write_text(f"observation_date,DTB3\n{body}\n")


def test_dtb3_defaults_to_the_bond_equivalent_basis_ust3m_uses(tmp_path: Path) -> None:
    _write_dtb3(tmp_path, [("1979-12-31", "12.00"), ("1980-06-02", "."), ("1981-01-02", "14.00")])
    r = dtb3_short_rate(_IDX, root=tmp_path)
    d = dtb3_short_rate(_IDX, root=tmp_path, basis="discount")
    assert float(d.loc["1980-03-03"]) == pytest.approx(0.12)
    assert float(r.loc["1980-03-03"]) == pytest.approx(365 * 0.12 / (360 - 91 * 0.12))
    # FRED's "." is a missing print: carried forward from the last real one, never zero
    assert float(d.loc["1980-06-02"]) == pytest.approx(0.12)
    assert float(d.iloc[-1]) == pytest.approx(0.14)
    assert float(r.iloc[-1]) > float(d.iloc[-1])  # BEY sits above the discount yield


def test_bond_equivalent_conversion_matches_the_textbook_formula() -> None:
    bey = discount_to_bond_equivalent(pd.Series([0.05]))
    assert float(bey.iloc[0]) == pytest.approx(0.0513, abs=1e-4)


def test_off_host_every_reader_is_nan_not_zero(tmp_path: Path) -> None:
    assert dtb3_short_rate(_IDX, root=tmp_path).isna().all()
    assert french_country_dividend_credit("Japan", _IDX, root=tmp_path).isna().all()
    assert shiller_dividend_yield(_IDX, root=tmp_path).isna().all()
    assert french_country_dividend_return("Japan", root=tmp_path).empty


def _dat(local: dict[str, float], dollar: dict[str, float]) -> str:
    """A French country ``.Dat`` with the block order the real files use (dollar block first)."""

    def block(title: str, rows: dict[str, float]) -> list[str]:
        hdr = [
            f"     {title}      All 4 Data Items Not Reqd",
            "                -- BE/ME --   --- E/P ---   --- CE/P --   ------  Yld  -----",
            "          Mkt   High    Low   High    Low   High    Low   High    Low   Zero",
        ]
        return hdr + [f"{k}  {v:6.2f}   1.00   1.00" for k, v in rows.items()] + [""]

    lines = [""]
    lines += block("Value-Weight Dollar Returns", dollar)
    lines += block("Value-Weight Local  Returns", local)
    lines += ["Average of Annual Value-Weight Averages", "  2025  2950  68.71   6.38  10.69"]
    return "\n".join(lines)


def _write_french(root: Path, country: str, with_div: dict[str, float], wout: dict[str, float]):  # type: ignore[no-untyped-def]
    d = root / "raw" / "french"
    d.mkdir(parents=True, exist_ok=True)
    junk = dict.fromkeys(with_div, 99.0)  # the DOLLAR block must never be read
    for name, rows in (
        ("F-F_International_Countries.zip", with_div),
        ("F-F_International_Countries_Wout_Div.zip", wout),
    ):
        with zipfile.ZipFile(d / name, "w") as zf:
            zf.writestr(f"{country}.Dat", _dat(rows, junk))


def test_french_reads_only_the_local_monthly_block() -> None:
    s = parse_french_country_market(_dat({"198001": 2.5, "198002": -1.0}, {"198001": 99.0}))
    assert list(s.index.astype(str)) == ["1980-01", "1980-02"]
    assert s.tolist() == pytest.approx([0.025, -0.010])


def test_french_dividend_return_is_with_minus_without(tmp_path: Path) -> None:
    months = {f"1980{m:02d}": 1.0 for m in range(1, 13)} | {
        f"1981{m:02d}": 1.0 for m in range(1, 13)
    }
    wout = {k: v - 0.25 for k, v in months.items()}  # 0.25%/month = ~3%/yr dividends
    wout["198005"] = 1.01  # rounding: -0.01% gap is clipped to zero, not credited negative
    wout["198006"] = -20.0  # a 21% "dividend" is a file mismatch: dropped
    _write_french(tmp_path, "Japan", months, wout)
    g = french_country_dividend_return("Japan", root=tmp_path)
    assert float(g[pd.Period("1980-01", "M")]) == pytest.approx(0.0025)
    assert float(g[pd.Period("1980-05", "M")]) == 0.0
    assert pd.Period("1980-06", "M") not in g.index
    credit = french_country_dividend_credit("Japan", _IDX, root=tmp_path)
    assert credit.loc["1980-06"].isna().all()
    # charged back at credit·Δt over a whole month, the month's dividend return comes back
    dt = year_fractions(_IDX)
    march = _IDX[(_IDX.year == 1981) & (_IDX.month == 3)]
    accrued = float((credit * dt).loc[march].sum())
    assert accrued == pytest.approx(0.0025, rel=0.15)  # boundary bar straddles Feb/Mar
    year = _IDX[_IDX.year == 1981]
    assert float((credit * dt).loc[year].sum()) == pytest.approx(0.03, rel=0.02)


def _shiller_sheet() -> pd.DataFrame:
    head = [[np.nan, np.nan, np.nan], ["Stock Market Data", np.nan, np.nan]]
    head += [["Date", "P", "D"]]
    body = [[1979.09, 100.0, 5.0], [1979.1, 110.0, 5.5], [1979.11, 120.0, 6.0]]
    body += [[np.nan, "note", np.nan]]
    return pd.DataFrame(head + body)


def test_shiller_october_is_yyyy_dot_1() -> None:
    data = parse_shiller_data(_shiller_sheet())
    assert [str(p) for p in data.index] == ["1979-09", "1979-10", "1979-11"]
    assert float(data.loc[pd.Period("1979-10", "M"), "P"]) == 110.0


def test_shiller_yield_lands_on_its_own_months_bars(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    d = tmp_path / "raw" / "shiller"
    d.mkdir(parents=True)
    (d / "ie_data.xls").write_bytes(b"verbatim vendor bytes")
    monkeypatch.setattr(raw_carry.pd, "read_excel", lambda *a, **k: _shiller_sheet())
    idx = pd.date_range("1979-09-03", "1979-12-31", freq="B", tz="UTC")
    y = shiller_dividend_yield(idx, root=tmp_path)
    assert float(y.loc["1979-10-15"]) == pytest.approx(0.05)
    assert y.loc["1979-12"].isna().all()  # no December row: unmeasured, not carried


def test_unreadable_shiller_file_is_unmeasured(tmp_path: Path) -> None:
    d = tmp_path / "raw" / "shiller"
    d.mkdir(parents=True)
    (d / "ie_data.xls").write_bytes(b"not an excel file")
    assert shiller_dividend_yield(_IDX, root=tmp_path).isna().all()


def _write_eod(
    root: Path, exchange: str, code: str, close: pd.Series, adj: pd.Series | None = None
) -> None:
    d = root / "raw" / "eodhd" / "eod" / exchange
    d.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {
            "date": close.index.tz_localize(None),
            "open": close.values,
            "high": close.values,
            "low": close.values,
            "close": close.values,
            "adjusted_close": (adj if adj is not None else close).values,
            "volume": 1.0,
        }
    ).to_parquet(d / f"{code}.parquet")


def test_history_fills_only_the_unmeasured_dates_in_declared_order(tmp_path: Path) -> None:
    """HSI: the primary source EWH covers only the later segment; HSIDV fills first, then French
    fills what precedes HSIDV -- no measured value is touched."""
    idx = pd.date_range("1980-01-02", "1984-12-31", freq="B", tz="UTC")
    rng = np.random.default_rng(3)
    px = pd.Series(100 * np.cumprod(1 + rng.normal(0, 0.01, len(idx))), index=idx)
    _write_eod(tmp_path, "INDX", "HSI", px)
    # HSIDV (TR sibling) exists only from 1982; +4%/yr income over the price index
    late = idx[idx >= "1982-01-01"]
    tr = px.loc[late] * np.cumprod(np.full(len(late), 1 + 0.04 / 260))
    _write_eod(tmp_path, "INDX", "HSIDV", tr)
    # EWH (primary, US ETF) only from 1983 with 2%/yr distributions -> yield from 1984
    us = idx[idx >= "1983-01-03"]
    paid = pd.Series(0.0, index=us)
    paid.iloc[::63] = 0.005
    etf = pd.Series(50.0, index=us)
    _write_eod(tmp_path, "US", "EWH", etf, adj=etf * np.cumprod(1 + paid.values))
    months = {f"{y}{m:02d}": 1.0 for y in range(1980, 1985) for m in range(1, 13)}
    _write_french(tmp_path, "HongKong", months, {k: v - 0.5 for k, v in months.items()})

    legacy = indx_carry_convention(["HSI"], idx, root=tmp_path)
    full = indx_carry_convention(["HSI"], idx, root=tmp_path, history=True)
    assert legacy.credit is not None and full.credit is not None
    old, new = legacy.credit["HSI"], full.credit["HSI"]
    measured = old.notna()
    assert bool(measured.any()) and bool((~measured).any())
    pd.testing.assert_series_equal(new[measured], old[measured])  # never overwritten
    assert new.loc["1980-03":"1981-12"].notna().all()  # French fills before HSIDV exists
    assert float(new.loc["1980-03":"1981-12"].mean()) == pytest.approx(0.06, rel=0.05)
    dt = year_fractions(idx)
    era = (idx >= "1982-02-01") & (idx <= "1983-12-31")
    accrued = float((new * dt)[era].sum() / dt[era].sum())
    assert accrued == pytest.approx(0.04, rel=0.05)  # HSIDV (4%) beats French (6%)
    src = full.sources["HSI"]
    assert "fill INDX:HSIDV(" in src and "french:HongKong(" in src
    assert "fill" not in legacy.sources["HSI"]


def test_history_off_host_changes_nothing_and_says_so(tmp_path: Path) -> None:
    legacy = indx_carry_convention(["N225", "KS11"], _IDX, root=tmp_path)
    full = indx_carry_convention(["N225", "KS11"], _IDX, root=tmp_path, history=True)
    assert legacy.credit is not None and full.credit is not None
    pd.testing.assert_frame_equal(legacy.credit, full.credit)
    assert full.sources["N225"].endswith("fill french:Japan(unarchived)")
    assert full.sources["KS11"] == legacy.sources["KS11"]  # no history declared for Korea


# --- qs-2ytu.5: FRED DGS10 + constant-maturity bond total return ---------------------------


def test_fred_daily_drops_missing_prints_and_is_empty_off_host(tmp_path: Path) -> None:
    assert raw_carry.fred_daily("DGS10", root=tmp_path).empty
    d = tmp_path / "raw" / "fred"
    d.mkdir(parents=True)
    (d / "DGS10.csv").write_text(
        "observation_date,DGS10\n1990-01-02,7.94\n1990-01-03,.\n1990-01-04,7.92\n"
    )
    s = raw_carry.fred_daily("DGS10", root=tmp_path)
    assert list(s.round(2)) == [7.94, 7.92]  # the "." print is dropped, never zero
    assert str(s.index.tz) == "UTC"


def test_par_bond_prices_at_par_when_yield_equals_coupon() -> None:
    p = raw_carry.par_bond_price(np.array([0.04, 0.0]), np.array([0.04, 0.0]), 10.0)
    assert p == pytest.approx([1.0, 1.0])


def test_cmt_total_return_is_carry_when_flat_and_duration_times_move_otherwise() -> None:
    idx = pd.DatetimeIndex(["2020-01-01", "2020-01-02", "2020-01-03"], tz="UTC")
    flat = raw_carry.cmt_total_return(pd.Series([4.0, 4.0, 4.0], index=idx))
    assert np.isnan(flat.iloc[0])
    assert float(flat.iloc[1]) == pytest.approx(0.04 / 365.25)  # pure carry, ACT/365.25
    moved = raw_carry.cmt_total_return(pd.Series([4.0, 3.9, 4.0], index=idx))
    # a 10y par bond at 4% has modified duration ~8.2: a 10bp fall earns ~+0.82% (+ convexity)
    assert float(moved.iloc[1]) == pytest.approx(0.0082 + 0.04 / 365.25, abs=3e-4)
    assert float(moved.iloc[2]) < 0  # and the 10bp rise gives most of it back


_AUCTION_HEADER = (
    "record_date,cusip,security_type,security_term,auction_date,issue_date,maturity_date,"
    "announcemt_date,offering_amt,total_accepted,original_security_term,reopening,"
    "inflation_index_security,floating_rate\n"
)


def _write_auctions(root: Path, rows: list[str]) -> None:
    d = root / "raw" / "fiscaldata"
    d.mkdir(parents=True, exist_ok=True)
    (d / "auctions_query_notes_bonds.csv").write_text(_AUCTION_HEADER + "\n".join(rows) + "\n")


def test_treasury_auctions_types_dates_amounts_and_flags(tmp_path: Path) -> None:
    _write_auctions(
        tmp_path,
        [
            # vendor order is not trusted: the reader sorts by auction date
            "2020-02-28,9128ZZ,Note,9-Year 11-Month,2020-02-12,2020-02-18,2029-11-15,"
            "2020-02-06,24000000000,24010000000,10-Year,Yes,No,No",
            "1980-01-03,912827AA,Note,2-Year,1979-12-27,1980-01-03,1981-12-31,"
            "1979-12-18,4000000000,null,null,No,No,No",
        ],
    )
    a = raw_carry.treasury_auctions(root=tmp_path)
    assert list(a["cusip"]) == ["912827AA", "9128ZZ"]
    assert str(a["auction_date"].dt.tz) == "UTC"
    assert a.loc[0, "announcemt_date"] == pd.Timestamp("1979-12-18", tz="UTC")
    assert a.loc[1, "offering_amt"] == pytest.approx(24e9)
    assert np.isnan(a.loc[0, "total_accepted"])  # the vendor's "null" is missing, not 0
    # a reopening keeps its original term; a blank original term falls back to the term
    assert list(a["original_security_term"]) == ["2-Year", "10-Year"]
    assert list(a["reopening"]) == [False, True]
    assert not a["inflation_index_security"].any() and not a["floating_rate"].any()


def test_treasury_auctions_reads_the_coupon_schedule_fields_when_archived(tmp_path: Path) -> None:
    """qs-2ytu.29: ``int_rate`` / ``first_int_payment_date`` are typed when present; the
    fixture above lacks them, and there they come back all-missing (no read failure)."""
    d = tmp_path / "raw" / "fiscaldata"
    d.mkdir(parents=True)
    (d / "auctions_query_notes_bonds.csv").write_text(
        _AUCTION_HEADER.rstrip("\n") + ",int_rate,first_int_payment_date\n"
        "2026-09-30,91282X,Note,2-Year,2026-09-22,2026-09-30,2028-09-30,2026-09-17,"
        "69000000000,79388014800,2-Year,No,No,No,4.750000,2027-03-31\n"
        "1980-01-03,912827AA,Note,2-Year,1979-12-27,1980-01-03,1981-12-31,1979-12-18,"
        "4000000000,null,null,No,No,No,null,null\n"
    )
    a = raw_carry.treasury_auctions(root=tmp_path)
    assert np.isnan(a.loc[0, "int_rate"]) and pd.isna(a.loc[0, "first_int_payment_date"])
    assert a.loc[1, "int_rate"] == pytest.approx(4.75)
    assert a.loc[1, "first_int_payment_date"] == pd.Timestamp("2027-03-31", tz="UTC")

    _write_auctions(
        tmp_path,
        [
            "1980-01-03,X,Note,2-Year,1979-12-27,1980-01-03,1981-12-31,"
            "1979-12-18,1,1,2-Year,No,No,No"
        ],
    )
    b = raw_carry.treasury_auctions(root=tmp_path)
    assert b["int_rate"].isna().all() and b["first_int_payment_date"].isna().all()


def test_treasury_auctions_is_empty_off_host_and_refuses_a_full_page(tmp_path: Path) -> None:
    assert raw_carry.treasury_auctions(root=tmp_path).empty
    row = "1980-01-03,X,Note,2-Year,1979-12-27,1980-01-03,1981-12-31,1979-12-18,1,1,2-Year,No,No,No"
    _write_auctions(tmp_path, [row] * 10_000)
    with pytest.raises(ValueError, match="page cap"):
        raw_carry.treasury_auctions(root=tmp_path)
