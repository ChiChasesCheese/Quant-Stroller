"""instrument_spec — ``config/markets/*.yaml`` is the single source of truth for per-market
instrument specs (tick / lot / fee).

Both the vectorized research costs and the NautilusEngine e2e instrument read tick/lot/fee from
here, so they can't silently disagree (the yaml's A-share lot of 100 vs a Nautilus
``TestInstrumentProvider`` default of 1, or a hand-passed commission vs the configured one)."""

from __future__ import annotations

from dataclasses import dataclass

from quant.config import market_config


@dataclass(frozen=True)
class InstrumentSpec:
    """Per-market instrument parameters, read from the market yaml."""

    tick_size: float
    lot_size: float  # board lot; 0.0 means fractional sizing (crypto / FX)
    fee_bps: float  # per-side trading fee in basis points (taker / commission)


def instrument_spec(market_full: str) -> InstrumentSpec:
    """Read ``config/markets/<market>.yaml`` into an :class:`InstrumentSpec`.

    ``fee_bps`` prefers an explicit bps rate (``taker_bps`` then ``commission_bps``); a per-share
    or absent commission (US is commission-free) yields 0. Missing tick/lot fall back to 0.01 / 1.0."""
    cfg = market_config(market_full)
    trading = cfg.get("trading", {})
    fees = cfg.get("fees", {})
    fee_bps = fees.get("taker_bps", fees.get("commission_bps", 0.0))
    return InstrumentSpec(
        tick_size=float(trading.get("tick_size", 0.01)),
        lot_size=float(trading.get("lot_size", 1.0)),
        fee_bps=float(fee_bps or 0.0),
    )
