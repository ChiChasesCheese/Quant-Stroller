"""Symbol — market-prefixed instrument identifier.

Layout:  <market>.<kind>.<code>

Examples:
  us.stock.AAPL
  crypto.spot.BTC/USDT
  cn.stock.000001          (future)
  onchain.eth.UNI          (future)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Self


@dataclass(frozen=True, slots=True)
class Symbol:
    market: str  # "us", "crypto", "cn", "onchain"
    kind: str  # "stock", "spot", "future", "option", "perp"
    code: str  # "AAPL", "BTC/USDT", "000001"

    def __str__(self) -> str:
        return f"{self.market}.{self.kind}.{self.code}"

    @property
    def market_full(self) -> str:
        """'us.stock' — used to look up config/markets/<market_full>.yaml."""
        return f"{self.market}.{self.kind}"

    @classmethod
    def parse(cls, s: str) -> Self:
        parts = s.split(".", 2)
        if len(parts) != 3:
            raise ValueError(
                f"Invalid symbol {s!r}; expected '<market>.<kind>.<code>' "
                f"e.g. 'us.stock.AAPL' or 'crypto.spot.BTC/USDT'"
            )
        market, kind, code = parts
        if not market or not kind or not code:
            raise ValueError(f"Empty component in symbol {s!r}")
        return cls(market=market, kind=kind, code=code)
