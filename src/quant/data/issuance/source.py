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

Signal #4 of the top-escape (bull-top) family — "super-IPO queue draining liquidity": a cluster of new
equity supply at the highs drains the last marginal buyer. The tradeable
quantity is the *intensity* of new-issuance filings, keyed by ``filing_date``
(the EDGAR dissemination date on the quarterly form index). A filing dated ``d``
is public only after ``d``; aligning a signal on ``d`` itself is lookahead, so
PIT selection (``pit.issuance_intensity``) counts only filings with
``filing_date < t``.

One record = one issuance filing (form_type x company x accession). We keep the
registration + priced-offering forms that mark genuine new supply:
``S-1``/``S-1/A`` (IPO registration & amendments) and ``424B*`` (the final
prospectus a priced offering disseminates). Shelf/secondary forms (S-3, etc.)
are a superset the caller can opt into via ``forms=``.
"""

from __future__ import annotations

import re

import pandas as pd
import requests

RECORD_COLS = [
    "accession",  # EDGAR accession number (natural key, unique per filing)
    "form_type",  # S-1 / S-1/A / 424B4 / ...
    "company",  # filer name as printed in the form index
    "cik",  # filer CIK (zero-stripped as the index prints it)
    "filing_date",  # EDGAR dissemination date (UTC midnight) — the PIT anchor
    "file_name",  # edgar/data/<cik>/<accession>.txt (provenance pointer)
]

# IPO / new-issuance forms: S-1 registers a first public offering, 424B4 is the
# final pricing prospectus a priced deal disseminates. S-1/A are amendments to a
# pending registration (the "queue"). The caller may widen this (e.g. add F-1 for
# foreign issuers, S-3/424B5 for follow-ons) via ``forms=``.
ISSUANCE_FORMS = frozenset({"S-1", "S-1/A", "424B4"})


def empty_records() -> pd.DataFrame:
    return pd.DataFrame(columns=RECORD_COLS)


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


class SecIssuanceSource:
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
