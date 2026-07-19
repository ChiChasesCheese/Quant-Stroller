"""New-issuance / IPO-supply typed family (source / store / pit).

EDGAR quarterly form-index filings keyed by ``filing_date`` (dissemination date).
Signal #4 of the 逃顶 bull-top family: a cluster of new equity supply (S-1 / 424B4)
at the highs drains the marginal buyer. The PIT anchor is ``filing_date`` — a
filing is never visible before it disseminated, so signals count only
``filing_date < t`` (see ``pit.issuance_intensity``).
"""

from quant.data.issuance.base import (
    ISSUANCE_FORMS,
    RECORD_COLS,
    IssuanceSource,
    empty_records,
)
from quant.data.issuance.pit import issuance_intensity, issuance_intensity_z
from quant.data.issuance.source import SecIssuanceSource, parse_form_idx
from quant.data.issuance.store import IssuanceStore

__all__ = [
    "ISSUANCE_FORMS",
    "RECORD_COLS",
    "IssuanceSource",
    "IssuanceStore",
    "SecIssuanceSource",
    "empty_records",
    "issuance_intensity",
    "issuance_intensity_z",
    "parse_form_idx",
]
