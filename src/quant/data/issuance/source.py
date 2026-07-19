"""SEC EDGAR quarterly form index → normalized new-issuance records.

Primary source: ``https://www.sec.gov/Archives/edgar/full-index/<YYYY>/QTR<n>/
form.idx`` — one fixed-width text file per quarter (1993→) listing *every*
dissemination, sorted by form type: ``Form Type | Company Name | CIK |
Date Filed | File Name``. One request per quarter (like the insider archiver),
carrying a ``User-Agent`` and staying far below SEC's 10 req/s ceiling.

``Date Filed`` is the EDGAR dissemination *date* (no intraday time on the index),
so ``filing_date`` is the PIT anchor at date granularity: a filing dated ``d`` is
tradeable only strictly after ``d`` (``pit.issuance_intensity`` enforces
``filing_date < t``). We keep the issuance forms only (``ISSUANCE_FORMS`` by
default) so the stored parquet stays small.
"""

from __future__ import annotations

import re

import pandas as pd
import requests

from quant.data.issuance.base import ISSUANCE_FORMS, RECORD_COLS, IssuanceSource, empty_records

_INDEX_URL = "https://www.sec.gov/Archives/edgar/full-index/{year}/QTR{q}/form.idx"

# form.idx data rows are fixed-width, fields padded apart by 2+ spaces; company
# names never contain a run of 2+ spaces, so a 2+-space split is unambiguous.
_ROW = re.compile(
    r"^(?P<form>\S.*?)\s{2,}"
    r"(?P<company>.+?)\s{2,}"
    r"(?P<cik>\d+)\s+"
    r"(?P<date>\d{4}-\d{2}-\d{2})\s+"
    r"(?P<file>edgar/\S+)\s*$"
)


def parse_form_idx(text: str, forms: frozenset[str] | None = None) -> pd.DataFrame:
    """Normalize one quarterly ``form.idx`` into RECORD_COLS (pure, no network).

    Skips the human preamble (everything up to and including the ``----`` rule),
    keeps rows whose ``Form Type`` is in ``forms`` (default ``ISSUANCE_FORMS``),
    and drops any line that does not match the fixed-width row shape. An
    accession is unique per filing, so the same file re-parsed is idempotent
    downstream.
    """
    keep = ISSUANCE_FORMS if forms is None else forms
    records: list[dict[str, object]] = []
    for line in text.splitlines():
        m = _ROW.match(line)
        if m is None:
            continue
        form = m.group("form").strip()
        if form not in keep:
            continue
        file_name = m.group("file").strip()
        # accession = the file stem (…/<accession>.txt); unique per dissemination.
        accession = file_name.rsplit("/", 1)[-1].removesuffix(".txt")
        records.append(
            {
                "accession": accession,
                "form_type": form,
                "company": m.group("company").strip(),
                "cik": m.group("cik").strip(),
                "filing_date": pd.Timestamp(m.group("date"), tz="UTC"),
                "file_name": file_name,
            }
        )
    if not records:
        return empty_records()
    return pd.DataFrame(records, columns=RECORD_COLS)


class SecIssuanceSource(IssuanceSource):
    name = "sec"

    def __init__(
        self,
        user_agent: str = "quant-research chizhang2048@gmail.com",
        timeout: float = 60.0,
    ) -> None:
        self.user_agent = user_agent
        self.timeout = timeout

    def fetch_quarter(self, quarter: str, forms: frozenset[str] | None = None) -> pd.DataFrame:
        """Download and normalize one quarter (e.g. "2024q1"). Raises on HTTP error."""
        year, q = int(quarter[:4]), int(quarter[5])
        resp = requests.get(
            _INDEX_URL.format(year=year, q=q),
            headers={"User-Agent": self.user_agent},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        return parse_form_idx(resp.text, forms=forms)
