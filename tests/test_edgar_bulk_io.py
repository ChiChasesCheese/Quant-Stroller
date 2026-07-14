"""Bulk EDGAR IO seam: quarter naming, zip reading, raw-zone loading, ticker map,
and the submissions-API incremental probe. Synthetic zips/JSON in tmp — zero network."""

from __future__ import annotations

import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.data.fundamentals.bulk import (
    has_new_filings,
    load_bulk_records,
    load_cik_tickers,
    parse_submissions,
    quarter_ids,
    read_quarter_zip,
)

_SUB_TSV = (
    "adsh\tcik\tname\tform\tperiod\tfy\tfp\tfiled\n"
    "0000000001-24-000001\t1\tALPHA CORP\t10-Q\t20240331\t2024\tQ1\t20240501\n"
)
_NUM_TSV = (
    "adsh\ttag\tversion\tcoreg\tddate\tqtrs\tuom\tvalue\tfootnote\n"
    "0000000001-24-000001\tNetIncomeLoss\tus-gaap/2024\t\t20240331\t1\tUSD\t5.0\t\n"
)


def _write_zip(path: Path) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("sub.txt", _SUB_TSV)
        zf.writestr("num.txt", _NUM_TSV)


def test_quarter_ids_spans_years_inclusive() -> None:
    assert quarter_ids("2023q3", "2024q2") == ["2023q3", "2023q4", "2024q1", "2024q2"]


def test_read_quarter_zip_parses_the_two_tsvs(tmp_path: Path) -> None:
    zpath = tmp_path / "2024q2.zip"
    _write_zip(zpath)
    df = read_quarter_zip(zpath)
    assert len(df) == 1
    assert df.iloc[0]["concept"] == "NetIncome"
    assert str(df.iloc[0]["filed_date"].date()) == "2024-05-01"


def test_load_bulk_records_reads_raw_zone_and_concats(tmp_path: Path) -> None:
    fsds = tmp_path / "raw" / "edgar" / "fsds"
    fsds.mkdir(parents=True)
    _write_zip(fsds / "2024q2.zip")
    _write_zip(fsds / "2024q3.zip")
    df = load_bulk_records(["2024q2", "2024q3"], root=tmp_path)
    assert len(df) == 2  # both quarters concatenated


def test_load_bulk_records_missing_quarter_fails_loud(tmp_path: Path) -> None:
    import pytest

    (tmp_path / "raw" / "edgar" / "fsds").mkdir(parents=True)
    with pytest.raises(FileNotFoundError, match="2024q2"):
        load_bulk_records(["2024q2"], root=tmp_path)


def test_load_cik_tickers_zero_pads_and_uppercases(tmp_path: Path) -> None:
    payload = {
        "0": {"cik_str": 320193, "ticker": "aapl", "title": "Apple Inc."},
        "1": {"cik_str": 789019, "ticker": "MSFT", "title": "MICROSOFT CORP"},
    }
    p = tmp_path / "company_tickers.json"
    p.write_text(json.dumps(payload))
    m = load_cik_tickers(p)
    assert m["0000320193"] == "AAPL"
    assert m["0000789019"] == "MSFT"


_SUBMISSIONS = {
    "cik": "320193",
    "filings": {
        "recent": {
            "accessionNumber": ["0000320193-24-000081", "0000320193-24-000050"],
            "form": ["10-Q", "8-K"],
            "filingDate": ["2024-05-03", "2024-04-15"],
            "acceptanceDateTime": ["2024-05-03T18:04:25.000Z", "2024-04-15T16:30:01.000Z"],
        }
    },
}


def test_parse_submissions_yields_filings_with_second_resolution_acceptance() -> None:
    df = parse_submissions(_SUBMISSIONS)
    assert list(df.columns) == ["accession", "form", "filed_date", "accepted"]
    assert len(df) == 2
    q = df[df["form"] == "10-Q"].iloc[0]
    assert str(q["filed_date"].date()) == "2024-05-03"
    assert q["accepted"] == pd.Timestamp("2024-05-03T18:04:25", tz="UTC")


def test_has_new_filings_only_counts_periodic_reports_after_since() -> None:
    # the 8-K on 04-15 is not a periodic report; the 10-Q on 05-03 is
    assert has_new_filings(_SUBMISSIONS, since=datetime(2024, 5, 1, tzinfo=UTC))
    assert not has_new_filings(_SUBMISSIONS, since=datetime(2024, 5, 4, tzinfo=UTC))


def test_read_quarter_zip_handles_windows_1252_bytes(tmp_path: Path) -> None:
    # real sub.txt carries filer names with latin-1 bytes (e.g. é) — must not crash
    zpath = tmp_path / "2024q4.zip"
    sub = _SUB_TSV.replace("ALPHA CORP", "CAFÉ CORP").encode("cp1252")
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("sub.txt", sub)
        zf.writestr("num.txt", _NUM_TSV)
    df = read_quarter_zip(zpath)
    assert len(df) == 1
