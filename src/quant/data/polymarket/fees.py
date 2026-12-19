"""feeType (vendor fee-schedule id, carried in the Gamma market payload) -> one-way taker bps.

Fee rates are data, not code: they have changed twice in 2026, all captured in the
fees.category_taker_bps table of polymarket_binary.yaml; unknown ids fall to the default
fees.taker_bps tier."""

from __future__ import annotations

from quant.config import market_config


def taker_fee_bps(fee_type: str | None) -> float:
    fees = market_config("polymarket.binary").get("fees", {})
    table: dict[str, float] = fees.get("category_taker_bps") or {}
    if fee_type and fee_type in table:
        return float(table[fee_type])
    return float(fees.get("taker_bps", 100.0))
