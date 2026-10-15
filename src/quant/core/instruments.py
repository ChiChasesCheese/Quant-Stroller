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
    fee_bps: float  # per-side aggressive (taker / commission) fee in basis points
    maker_bps: float  # per-side passive fee in basis points; may be negative (rebate)
    # quote currency of the market's bars (``trading.currency``); None = per instrument
    # (FX / crypto pairs: the quote leg, :func:`quote_currency`) -- qs-2ytu.26
    currency: str | None = None


def instrument_spec(market_full: str) -> InstrumentSpec:
    """Read ``config/markets/<market>.yaml`` into an :class:`InstrumentSpec`.

    ``fee_bps`` prefers an explicit bps rate (``taker_bps`` then ``commission_bps``); a per-share
    or absent commission (US is commission-free) yields 0. ``maker_bps`` is the passive-side fee,
    falling back to ``fee_bps`` when the yaml omits it (and may be negative = rebate). Missing
    tick/lot fall back to 0.01 / 1.0. The standardized fee block keys mirror
    :class:`quant.backtest.execution.FeeSpec`."""
    cfg = market_config(market_full)
    trading = cfg.get("trading", {})
    fees = cfg.get("fees", {})
    fee_bps = float(fees.get("taker_bps", fees.get("commission_bps", 0.0)) or 0.0)
    maker_raw = fees.get("maker_bps")
    maker_bps = fee_bps if maker_raw is None else float(maker_raw)
    return InstrumentSpec(
        tick_size=float(trading.get("tick_size", 0.01)),
        lot_size=float(trading.get("lot_size", 1.0)),
        fee_bps=fee_bps,
        maker_bps=maker_bps,
        currency=None if trading.get("currency") is None else str(trading["currency"]),
    )


def quote_currency(market_full: str, code: str) -> str | None:
    """The currency ``code``'s bars on ``market_full`` are quoted in (qs-2ytu.26).

    The market yaml's ``trading.currency`` when it names one (us.stock USD, cn.stock CNY, ...).
    A market that leaves it null quotes per instrument: a ``BASE/QUOTE`` pair (``BTC/USDT``,
    ``BTC/USDT:USDT``) or a six-letter FX pair (``EURUSD``) is quoted in its quote leg, as
    ``quant.backtest.nautilus_engine._instrument_for`` reads it. Anything else is ``None``:
    unknown, and the caller has to declare it."""
    ccy = instrument_spec(market_full).currency
    if ccy is not None:
        return ccy
    pair = code if "/" in code else f"{code[:3]}/{code[3:]}" if len(code) == 6 else ""
    quote = pair.partition("/")[2].partition(":")[0].upper()
    return quote if quote.isalpha() else None
