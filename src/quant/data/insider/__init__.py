"""SEC Form 4 insider-transactions typed family (source / store / pit).

Event data keyed by SEC filing: one row per (accession x reporting owner x
non-derivative transaction). The PIT anchor is ``filing_date`` (the EDGAR
acceptance date) — a trade is never visible before its filing was accepted,
and the quarterly datasets carry acceptance only at date granularity, so
signals become tradeable the first session *after* ``filing_date``.
"""

from quant.data.insider.base import RECORD_COLS, InsiderSource, empty_records
from quant.data.insider.pit import (
    apply_amendments,
    drop_routine_trades,
    net_buyer_ratio,
)
from quant.data.insider.source import SecForm4Source, parse_form345_zip
from quant.data.insider.store import InsiderStore

__all__ = [
    "RECORD_COLS",
    "InsiderSource",
    "InsiderStore",
    "SecForm4Source",
    "apply_amendments",
    "drop_routine_trades",
    "empty_records",
    "net_buyer_ratio",
    "parse_form345_zip",
]
