"""US IPO calendar axis — listing events, PIT selectors, survivorship-complete by design.

    from quant.data.ipo import IPOCalendarStore, listings, cohort_close

    records = IPOCalendarStore().read()          # every 2019+ US listing, delisted included
    cohort = listings(records, exclude_spacs=True)
    panel = cohort_close(close, cohort.set_index("symbol")["ipo_date"], max_age=60)

Archive it with ``uv run python scripts/ipo_archive.py`` (calendar + post-listing bars into
the gitignored ``data/ipo/``). Contract: ``config/data_contracts/us_ipo.yaml``.
"""

from quant.data.ipo.pit import (
    cohort_close,
    event_age,
    first_bar_matches_listing,
    listing_intensity,
    listings,
)
from quant.data.ipo.source import (
    RECORD_COLS,
    StockAnalysisIPOSource,
    empty_records,
    is_spac,
    parse_ipo_payload,
)
from quant.data.ipo.store import IPOCalendarStore

__all__ = [
    "RECORD_COLS",
    "IPOCalendarStore",
    "StockAnalysisIPOSource",
    "cohort_close",
    "empty_records",
    "event_age",
    "first_bar_matches_listing",
    "is_spac",
    "listing_intensity",
    "listings",
    "parse_ipo_payload",
]
