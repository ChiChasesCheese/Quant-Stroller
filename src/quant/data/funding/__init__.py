"""Crypto perp funding-rate data line (backlog qs-m2w).

Raw = verbatim Binance Vision zips under a gitignored root (default
``data/funding/``), archived by ``scripts/funding_archive.py``. Loaders
normalize on read (schema-on-read, like the rest of raw → bars → panel);
Deribit is the reconciliation source. Contract:
``config/data_contracts/crypto_funding.yaml``.
"""

from quant.data.funding.binance_vision import (
    FUNDING_COLUMNS,
    FUNDING_UNIVERSE,
    KLINES_COLUMNS,
    archive_funding,
    archive_klines,
    archive_metrics,
    funding_zip_url,
    klines_zip_url,
    load_funding,
    load_klines_close,
    metrics_zip_url,
    parse_funding_zip,
    parse_klines_zip,
)
from quant.data.funding.deribit import parse_funding_history, reconcile_funding
from quant.data.funding.panel import annualized_funding, daily_funding_sum

__all__ = [
    "FUNDING_COLUMNS",
    "FUNDING_UNIVERSE",
    "KLINES_COLUMNS",
    "annualized_funding",
    "archive_funding",
    "archive_klines",
    "archive_metrics",
    "daily_funding_sum",
    "funding_zip_url",
    "klines_zip_url",
    "load_funding",
    "load_klines_close",
    "metrics_zip_url",
    "parse_funding_history",
    "parse_funding_zip",
    "parse_klines_zip",
    "reconcile_funding",
]
