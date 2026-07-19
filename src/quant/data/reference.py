"""US static shares-outstanding + sector reference — the F1 ``size`` / industry data source.

The five price/volume style factors need nothing but bars, but ``size`` (log market cap) needs
a share count and industry dummies need a ``{ticker: sector}`` map — neither derivable from
price. This module reads the committed, slow-moving table
``market_data/reference/us_static_shares_gics.csv`` (seeded by ``scripts/seed_us_static_reference.py``
from Yahoo ``quoteSummary``; the paid EODHD tier 403s on ``/api/fundamentals``) and hands the
risk layer exactly the ``(shares, sector_map)`` pair :func:`quant.risk.market.market_exposures`
consumes.

The table is deliberately **static / non-PIT** (an ``as_of`` column stamps the snapshot date):
``size`` uses only the cross-sectional *rank* of ``ln(market cap)``, which is insensitive to a
share count's modest time drift, so a present-day snapshot over history leaks no future
information. A name the vendor has purged (bankruptcies, old tickers) resolves to NaN shares /
empty sector — it is **dropped, never guessed**, so the caller simply gets NaN ``size`` and 0 in
every sector dummy for it (the honest degradation ``style_exposures`` already handles).
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

import pandas as pd

from quant.config import PROJECT_ROOT

_DEFAULT_PATH = PROJECT_ROOT / "market_data" / "reference" / "us_static_shares_gics.csv"


def us_static_reference(
    tickers: Iterable[str],
    *,
    path: Path | str | None = None,
) -> tuple[pd.Series, dict[str, str]]:
    """Load real shares outstanding + sector for ``tickers`` from the committed static table.

    Args:
        tickers: the universe to resolve (typically a close panel's columns).
        path: override the table location (defaults to the committed
            ``market_data/reference/us_static_shares_gics.csv``); mainly for tests.

    Returns:
        ``(shares, sector_map)`` restricted to ``tickers``:

        * ``shares`` — a ``float`` Series indexed by ticker; a name absent from the table or with
          a blank share count is simply omitted (its ``size`` becomes NaN downstream, never faked).
        * ``sector_map`` — ``{ticker: sector}`` only for names with a non-empty sector.
    """
    p = Path(path) if path is not None else _DEFAULT_PATH
    wanted = [str(t) for t in tickers]
    if not p.exists():
        return pd.Series(dtype=float), {}

    ref = pd.read_csv(p).set_index("ticker")
    present = [t for t in wanted if t in ref.index]

    shares = pd.to_numeric(ref.loc[present, "shares_outstanding"], errors="coerce").dropna()
    shares.index = shares.index.astype(str)

    sector_map = {
        str(t): str(ref.loc[t, "sector"])
        for t in present
        if isinstance(ref.loc[t, "sector"], str) and str(ref.loc[t, "sector"]).strip()
    }
    return shares.astype(float), sector_map
