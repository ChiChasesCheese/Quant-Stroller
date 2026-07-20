"""New-issuance / IPO-supply typed family: SEC registration & prospectus filings.

Signal #4 of the 逃顶 (bull-top) family — "超级 IPO 排队吸血": a cluster of new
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

from abc import ABC, abstractmethod

import pandas as pd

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


class IssuanceSource(ABC):
    name: str = "base"

    @abstractmethod
    def fetch_quarter(self, quarter: str, forms: frozenset[str] | None = None) -> pd.DataFrame:
        """Issuance records (columns = RECORD_COLS) for one quarter, e.g. "2024q1"."""
