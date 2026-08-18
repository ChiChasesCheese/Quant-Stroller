"""Canonical sentiment-series catalog: one id, mapped to each vendor's symbol.

The canonical id (``CRYPTO_FNG``, ...) is what the rest of the codebase keys off;
the catalog records which provider serves it and the value convention. All
sentiment indices here follow the **Fear & Greed convention**: a 0-100 level
where **higher = greedier** (0 = extreme fear, 100 = extreme greed). Keeping one
orientation means a composite can average ids without per-series sign juggling.

``kind``:
* ``index``  - an externally published composite (fetched by a source).
* ``derived``- computed from data we already own (no fetch; built in
  :mod:`quant.sentiment.indicators`), catalogued so it has a stable id in a panel.

Free-tier note: only ``CRYPTO_FNG`` has a live keyless source today. The rest are
paved ids for feeds that are paid / gated / not-yet-wired - see
:class:`quant.data.sentiment.sources.alt_me_fng_src.SentimentAccessError`."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SentimentSeries:
    id: str
    kind: str  # "index" | "derived"
    provider: str  # "alternative.me" | "derived" | "aaii" | "cnn" | ...
    free: bool
    description: str


_SERIES = [
    SentimentSeries(
        "CRYPTO_FNG",
        "index",
        "alternative.me",
        True,
        "Crypto Fear & Greed (0=extreme fear .. 100=extreme greed), daily, keyless",
    ),
    # Derived from the committed macro layer - no external fetch, PIT-clean.
    SentimentSeries(
        "FNG_EQUITY",
        "derived",
        "derived",
        True,
        "CNN-style equity Fear & Greed rebuilt from owned macro/price data (proxy)",
    ),
    # Paved stubs - real feeds are paid / gated / not-yet-wired.
    SentimentSeries("AAII_BULL_BEAR", "index", "aaii", False, "AAII bull-bear spread (weekly)"),
    SentimentSeries("CNN_FNG", "index", "cnn", False, "CNN Fear & Greed official series"),
    SentimentSeries("PUT_CALL", "index", "cboe", False, "CBOE total put/call ratio"),
]

SERIES: dict[str, SentimentSeries] = {s.id: s for s in _SERIES}


def get_series(series_id: str) -> SentimentSeries:
    if series_id not in SERIES:
        raise KeyError(f"unknown sentiment series {series_id!r}; known: {sorted(SERIES)}")
    return SERIES[series_id]
