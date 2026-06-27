"""Bulk-ingest the top majors we need for the 3 strategies.

Survivorship-bias note:
  The list below is a *fixed* ex-ante universe. Each coin is a top-15 market-cap
  asset as of 2025 that was already actively traded by 2021-01-01 or its
  listing date. We do NOT use a point-in-time market-cap index (that would
  require a separate cap dataset). Consequence: coins that later died are
  missing (survivorship bias). We accept that for a research-grade backtest;
  a production system must use a point-in-time universe from coingecko/cmc.

Missing-data policy:
  Coins listed mid-sample simply have NaN returns before listing. The
  cross-sectional strategy must not rank assets with NaN returns, which is
  handled in CSMomentum.
"""

from __future__ import annotations

import time
from datetime import UTC

from loguru import logger

from quant.core.symbols import Symbol
from quant.data.ingest import ingest

START = "2020-01-01"  # OKX has BTC/ETH back this far; smaller alts autotrim


UNIVERSE = [
    # Core majors — full sample (2020-01-01 +)
    "BTC/USDT",
    "ETH/USDT",
    "XRP/USDT",
    "ADA/USDT",
    "DOGE/USDT",
    "LINK/USDT",
    "LTC/USDT",
    "DOT/USDT",
    "AVAX/USDT",
    "SOL/USDT",
    # Extended set — later-listed majors for cross-sectional diversity
    "ATOM/USDT",
    "UNI/USDT",
    "NEAR/USDT",
    "AAVE/USDT",
    "MKR/USDT",
    "FIL/USDT",
    "APT/USDT",
    "ARB/USDT",
    "OP/USDT",
    "SUI/USDT",
]


def main() -> None:
    from datetime import datetime

    start_dt = datetime.fromisoformat(START).replace(tzinfo=UTC)
    for code in UNIVERSE:
        sym = Symbol(market="crypto", kind="spot", code=code)
        try:
            df = ingest(sym, start=start_dt, timeframe="1d", crypto_exchange="okx")
            logger.info(
                f"  {code}: {len(df)} rows, {df['ts'].min().date()} → {df['ts'].max().date()}"
            )
        except Exception as e:
            logger.warning(f"  {code}: failed ({e})")
        time.sleep(0.2)  # be polite to OKX's rate limiter


if __name__ == "__main__":
    main()
