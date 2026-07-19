"""SEC new-issuance line — parser / store / PIT spec (signal #4, 逃顶 family).

Synthetic data only, zero network. The EDGAR quarterly ``form.idx`` is a
fixed-width text index (Form Type | Company | CIK | Date Filed | File Name);
``parse_form_idx`` keeps the issuance forms and normalizes them. The PIT anchor
is filing_date (EDGAR dissemination date — the index carries no intraday time),
so a filing dated d is tradeable only strictly AFTER d
(``pit.issuance_intensity`` enforces filing_date < t).
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.data.issuance.base import RECORD_COLS
from quant.data.issuance.source import parse_form_idx

# ---- a synthetic form.idx (real preamble + rule, then fixed-width rows) --------

_PREAMBLE = """Description:           Master Index of EDGAR Dissemination Feed by Form Type
Last Data Received:    March 31, 2024
Comments:              webmaster@sec.gov

Form Type   Company Name                                                  CIK         Date Filed  File Name
---------------------------------------------------------------------------------------------------------------------------------------------
"""


def _row(form: str, company: str, cik: str, date: str, accession: str) -> str:
    file_name = f"edgar/data/{cik}/{accession}.txt"
    return f"{form:<16}{company:<62}{cik:<12}{date}  {file_name}"


def _idx(rows: list[str]) -> str:
    return _PREAMBLE + "\n".join(rows) + "\n"


# ---- parser --------------------------------------------------------------------


def test_parse_normalizes_one_ipo_prospectus_row() -> None:
    text = _idx(
        [
            _row(
                "424B4",
                "60 DEGREES PHARMACEUTICALS, INC.",
                "1946563",
                "2024-01-31",
                "0001213900-24-008068",
            )
        ]
    )
    out = parse_form_idx(text)
    assert list(out.columns) == RECORD_COLS
    assert len(out) == 1
    row = out.iloc[0]
    assert row["accession"] == "0001213900-24-008068"
    assert row["form_type"] == "424B4"
    assert row["company"] == "60 DEGREES PHARMACEUTICALS, INC."
    assert row["cik"] == "1946563"
    assert row["filing_date"] == pd.Timestamp("2024-01-31", tz="UTC")
    assert row["file_name"] == "edgar/data/1946563/0001213900-24-008068.txt"


def test_parse_keeps_only_issuance_forms() -> None:
    text = _idx(
        [
            _row("S-1", "IPO CO", "111", "2024-02-01", "acc-s1"),
            _row("S-1/A", "IPO CO", "111", "2024-02-10", "acc-s1a"),
            _row("424B4", "PRICED CO", "222", "2024-02-13", "acc-424"),
            _row("10-K", "BORING CO", "333", "2024-02-14", "acc-10k"),
            _row("8-K", "NEWS CO", "444", "2024-02-15", "acc-8k"),
            _row("S-3", "SHELF CO", "555", "2024-02-16", "acc-s3"),  # follow-on, not default
        ]
    )
    out = parse_form_idx(text)
    assert sorted(out["form_type"].unique()) == ["424B4", "S-1", "S-1/A"]
    assert "acc-10k" not in set(out["accession"])
    assert "acc-s3" not in set(out["accession"])


def test_parse_forms_override_widens_selection() -> None:
    text = _idx(
        [
            _row("S-1", "IPO CO", "111", "2024-02-01", "acc-s1"),
            _row("S-3", "SHELF CO", "555", "2024-02-16", "acc-s3"),
        ]
    )
    out = parse_form_idx(text, forms=frozenset({"S-3"}))
    assert list(out["form_type"]) == ["S-3"]
    assert list(out["accession"]) == ["acc-s3"]


def test_parse_skips_preamble_and_malformed_lines() -> None:
    text = _idx(
        [
            _row("424B4", "GOOD CO", "222", "2024-02-13", "acc-good"),
            "424B4   this line has no CIK/date/file and must be dropped",
            "",  # blank
        ]
    )
    out = parse_form_idx(text)
    assert list(out["accession"]) == ["acc-good"]


def test_parse_company_name_with_single_spaces_survives() -> None:
    # company names carry single spaces; only 2+-space runs separate fields
    text = _idx([_row("S-1", "A B C Holdings Group Inc", "999", "2024-03-01", "acc-abc")])
    out = parse_form_idx(text)
    assert out.iloc[0]["company"] == "A B C Holdings Group Inc"


def test_parse_empty_index_returns_empty_frame() -> None:
    out = parse_form_idx(_idx([]))
    assert out.empty
    assert list(out.columns) == RECORD_COLS


# ---- store ---------------------------------------------------------------------


def _rec(accession: str, form: str, filed: str, company: str = "CO", cik: str = "111") -> dict:
    return {
        "accession": accession,
        "form_type": form,
        "company": company,
        "cik": cik,
        "filing_date": pd.Timestamp(filed, tz="UTC"),
        "file_name": f"edgar/data/{cik}/{accession}.txt",
    }


def test_store_write_is_idempotent(tmp_path: Path) -> None:
    from quant.data.issuance.store import IssuanceStore

    store = IssuanceStore(root=tmp_path)
    batch = pd.DataFrame([_rec("acc-1", "424B4", "2024-02-13")])
    assert store.write(batch) == 1
    store.write(batch)  # re-ingesting the same quarter must not duplicate
    assert len(store.read()) == 1


def test_store_read_filters_forms_and_latest_filing(tmp_path: Path) -> None:
    from quant.data.issuance.store import IssuanceStore

    store = IssuanceStore(root=tmp_path)
    assert store.latest_filing() is None
    store.write(
        pd.DataFrame(
            [
                _rec("acc-1", "S-1", "2024-02-05"),
                _rec("acc-2", "424B4", "2024-03-09"),
            ]
        )
    )
    assert list(store.read(forms=frozenset({"S-1"}))["accession"]) == ["acc-1"]
    assert store.latest_filing() == pd.Timestamp("2024-03-09", tz="UTC")


# ---- pit: the death line -------------------------------------------------------


def test_filing_is_invisible_until_after_its_dissemination_date() -> None:
    from quant.data.issuance.pit import issuance_intensity

    records = pd.DataFrame([_rec("acc-1", "424B4", "2024-02-03")])
    dates = pd.DatetimeIndex(
        [pd.Timestamp("2024-02-03", tz="UTC"), pd.Timestamp("2024-02-28", tz="UTC")]
    )
    out = issuance_intensity(records, dates, window_days=90)
    # filing dated d is NOT counted at t = d (date-granular dissemination)
    assert out.loc[pd.Timestamp("2024-02-03", tz="UTC")] == 0.0
    assert out.loc[pd.Timestamp("2024-02-28", tz="UTC")] == 1.0


def test_intensity_counts_filings_in_window() -> None:
    from quant.data.issuance.pit import issuance_intensity

    records = pd.DataFrame(
        [
            _rec("acc-1", "S-1", "2024-01-05"),
            _rec("acc-2", "424B4", "2024-01-20"),
            _rec("acc-3", "S-1/A", "2024-02-10"),
        ]
    )
    t = pd.Timestamp("2024-03-01", tz="UTC")
    out = issuance_intensity(records, pd.DatetimeIndex([t]), window_days=90)
    assert out.loc[t] == 3.0


def test_intensity_window_expires_old_filings() -> None:
    from quant.data.issuance.pit import issuance_intensity

    records = pd.DataFrame([_rec("acc-1", "424B4", "2024-01-05")])
    inside = pd.Timestamp("2024-03-01", tz="UTC")  # ~56 days later
    outside = pd.Timestamp("2024-06-01", tz="UTC")  # > 90 days later
    out = issuance_intensity(records, pd.DatetimeIndex([inside, outside]), window_days=90)
    assert out.loc[inside] == 1.0
    assert out.loc[outside] == 0.0


def test_intensity_honors_forms_filter() -> None:
    from quant.data.issuance.pit import issuance_intensity

    records = pd.DataFrame(
        [_rec("acc-1", "S-1", "2024-01-10"), _rec("acc-2", "424B4", "2024-01-11")]
    )
    t = pd.Timestamp("2024-02-15", tz="UTC")
    out = issuance_intensity(records, pd.DatetimeIndex([t]), forms=frozenset({"424B4"}))
    assert out.loc[t] == 1.0


def test_intensity_empty_records_reads_zero() -> None:
    from quant.data.issuance.base import empty_records
    from quant.data.issuance.pit import issuance_intensity

    dates = pd.DatetimeIndex([pd.Timestamp("2024-02-28", tz="UTC")])
    out = issuance_intensity(empty_records(), dates)
    assert (out == 0.0).all()


def test_intensity_z_is_neutral_without_baseline() -> None:
    from quant.data.issuance.pit import issuance_intensity_z

    records = pd.DataFrame([_rec("acc-1", "424B4", "2024-01-05")])
    dates = pd.date_range("2024-02-01", periods=5, freq="B", tz="UTC")
    z = issuance_intensity_z(records, dates)
    # no NaN/inf leaks out; short history reads neutral 0.0
    assert not z.isna().any()
    assert (z.abs() < 1e9).all()


# ---- provider (the DataProvider seam) ------------------------------------------


def test_issuance_provider_broadcasts_market_gauge_across_codes() -> None:
    from quant.alpha.providers import IssuanceProvider

    records = pd.DataFrame(
        [_rec("acc-1", "S-1", "2024-01-05"), _rec("acc-2", "424B4", "2024-01-20")]
    )
    dates = pd.date_range("2024-02-01", periods=6, freq="B", tz="UTC")
    codes = ["AAPL", "MSFT", "NVDA"]
    panels = IssuanceProvider("us.stock", records=records, dates=dates, codes=codes).panels(
        "us.stock"
    )
    assert set(panels) == {"issuance_z"}
    panel = panels["issuance_z"]
    assert list(panel.columns) == codes
    assert len(panel) == len(dates)
    # market-wide gauge → every ticker sees the same value on a given day
    assert (panel.nunique(axis=1) == 1).all()


def test_issuance_provider_empty_records_keeps_axis_present() -> None:
    from quant.alpha.providers import IssuanceProvider
    from quant.data.issuance.base import empty_records

    dates = pd.date_range("2024-02-01", periods=3, freq="B", tz="UTC")
    panels = IssuanceProvider(
        "us.stock", records=empty_records(), dates=dates, codes=["AAPL"]
    ).panels("us.stock")
    assert set(panels) == {"issuance_z"}
    assert panels["issuance_z"].empty


# ---- data contract -------------------------------------------------------------


def test_contract_declares_pit_and_validates_synthetic_sample() -> None:
    from quant.data.contract import load_contract, validate_contract
    from quant.data.issuance.base import RECORD_COLS as COLS
    from quant.data.quality import Severity

    contract = load_contract(
        Path(__file__).resolve().parents[2] / "config" / "data_contracts" / "us_issuance.yaml"
    )
    assert contract.id == "us.issuance"
    assert contract.pit is True
    assert contract.stage == "raw"
    assert "filing_date" in contract.notes and "lookahead" in contract.notes.lower()

    rows = [_rec(f"acc-{i}", "424B4", "2024-02-13", cik=f"{i}") for i in range(150)]
    sample = pd.DataFrame(rows)[COLS]
    verdict = validate_contract(contract, sample, check_coverage_start=False)
    assert verdict.verdict is Severity.OK


# ---- archiver helpers ----------------------------------------------------------


def test_quarter_range_spans_year_boundary() -> None:
    from scripts.issuance_archive import quarter_range

    assert quarter_range("2019q3", "2020q2") == ["2019q3", "2019q4", "2020q1", "2020q2"]
    assert quarter_range("2020q1", "2020q1") == ["2020q1"]
