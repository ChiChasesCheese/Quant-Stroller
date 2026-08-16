"""US IPO calendar — the listing-event axis (ticker x first trading date x offer price).

This is a **new data axis**, not another archive endpoint of the price family: the
economic content is *when a company became publicly tradeable and on what terms*, which
no OHLCV feed carries. It is also distinct from the existing EDGAR issuance axis
(``quant.data.issuance``), which counts S-1/424B filings as a *market-level supply gauge*
— aggregate intensity, no tickers, no cross-section. This axis names the individual
issuers, which is what a post-IPO cross-sectional study needs.

One record = one US listing event (symbol x ipo_date).

**PIT discipline.** Of the stored columns, only ``symbol`` / ``company`` / ``ipo_date`` /
``offer_price`` are known at the listing itself; ``delisted`` is a property of the
vendor's *snapshot today* and is therefore forward-looking on every historical date. It
is stored anyway — dropping it would throw away the very fact that makes the record set
survivorship-*complete*, and a coverage audit needs it — but it must never reach a signal.
:mod:`quant.data.ipo.pit` is the seam that enforces this: its selectors return PIT columns
only, so a researcher who goes through it cannot pick up the leak by accident.

**SPACs are classified, not deleted.** A blank-check shell that trades in a $0.03 band
around its $10 trust value is a different instrument from an operating-company IPO, and
pooling them buries a real cross-section under several hundred near-constant series (the
2020-21 cohort is majority SPAC). :func:`is_spac` derives the flag from fields known at
listing (name + offer price) so the split itself carries no lookahead, and the records
keep both kinds — the *experiment* declares which pool it claims on, in the open.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod

import pandas as pd

RECORD_COLS = [
    "symbol",  # trading ticker as of the listing (natural key with ipo_date)
    "company",  # issuer name as the vendor prints it
    "ipo_date",  # first trading date (UTC midnight) — the event anchor
    "offer_price",  # priced offer in USD; NaN when the vendor has none (direct listings)
    "delisted",  # SNAPSHOT-ONLY: no longer listed as of the fetch. NOT PIT — never a signal.
    "vendor",  # provenance
]

#: Blank-check issuers name themselves after the transaction they intend to do. The pattern
#: is deliberately anchored on the *acquisition-vehicle* vocabulary rather than on "Corp"
#: alone, so an operating company that happens to be a "Capital Corp" is not swept up.
_SPAC_NAME = re.compile(
    r"\b(?:acquisition|acquisitions|blank\s+check)\b.*\b(?:corp|corporation|co|company|inc|"
    r"holdings|ltd|limited|plc|group)\b|\bacquisition\s+(?:corp|corporation|company)\b",
    re.IGNORECASE,
)

#: Every US SPAC prices its trust units at exactly $10.00 (occasionally $20.00). This is the
#: PRIMARY rule and it fires alone, because the name pattern alone is far too leaky: of the
#: 2019-2026 calendar's $10.00 listings, ~40% carry no "Acquisition" in their name at all
#: (Churchill Capital Corp X, Pioneer Merger Corp., Colicity, "two"), and no reproducible
#: regex catches that vocabulary. The known cost of the price rule is roughly 10-15% of the
#: $10.00 bucket — genuine small operating IPOs, mostly mutual-holding-company bank
#: conversions (Richmond Mutual Bancorporation, 1895 Bancorp) — which it removes from the
#: cross-section. That trade is taken deliberately: those conversions are themselves a
#: distinct instrument with their own return pattern, and losing ~50 names beats leaving
#: several hundred near-constant $10 trust shells in a study of post-listing returns.
_SPAC_OFFER = 10.0
_SPAC_OFFER_ALT = 20.0


def empty_records() -> pd.DataFrame:
    """The canonical "no listings" frame, with dtypes (see ``data/base.empty_bars``)."""
    return pd.DataFrame(
        {
            "symbol": pd.Series(dtype="object"),
            "company": pd.Series(dtype="object"),
            "ipo_date": pd.Series(dtype="datetime64[ns, UTC]"),
            "offer_price": pd.Series(dtype="float64"),
            "delisted": pd.Series(dtype="bool"),
            "vendor": pd.Series(dtype="object"),
        }
    )


def is_spac(company: pd.Series, offer_price: pd.Series) -> pd.Series:
    """Blank-check flag from listing-time fields only: a $10.00 offer, or a shell name at $20.

    Both inputs are known when the deal prices, so the split introduces no lookahead. See
    :data:`_SPAC_OFFER` for why the price rule fires on its own and what it costs.
    """
    offer = pd.to_numeric(offer_price, errors="coerce")
    name_hit = company.fillna("").astype(str).str.contains(_SPAC_NAME, regex=True)
    flag = offer.eq(_SPAC_OFFER) | (name_hit & offer.eq(_SPAC_OFFER_ALT))
    return flag.fillna(False).astype(bool).rename("is_spac")


class IPOCalendarSource(ABC):
    """A vendor of listing events. One method: give me a calendar year of them."""

    name: str = "base"

    @abstractmethod
    def fetch_year(self, year: int) -> pd.DataFrame:
        """All listings with ``ipo_date`` in ``year`` (columns = RECORD_COLS)."""
