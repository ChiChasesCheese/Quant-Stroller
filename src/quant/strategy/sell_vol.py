"""sell_vol — turn an option-chain snapshot into a short-straddle order set (qs-y1na, cob4/5).

The crypto sell-vol pod's TRADABLE structure. This is deliberately NOT the variance carry that
`research/crypto_sellvol_gate_e2e.py` gates: a true variance-swap replication needs the whole
strike strip, and the measured half-spread on short-dated 5-15% OTM wings is ~36 vol points
(versus ~1.2 at the money) — the wings are unaffordable, so the thing you can actually sell is
a near-ATM straddle, delta-hedged. That is a path-dependent payoff and a DIFFERENT bet from
the variance carry; treating one's backtest as evidence for the other is the gap this module
exists to make explicit rather than paper over.

Why a pure selector instead of a :class:`~quant.strategy.base.Strategy` subclass: that ABC's
contract is ``signals(bars) -> Signal`` — long/short entry booleans over a bar panel. An
option book picks *instruments* (which strike, which expiry) and sizes a *hedge*; forcing it
through a bar-panel signal API would be a costume. The hard, testable part — contract
selection and hedge sizing — is a pure function of a chain snapshot here; wiring it to
:class:`~quant.broker.paper_options.PaperOptionsBroker` is thin glue at the call site.

Per the design spec, the delta hedge lives HERE, never inside the broker.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import final

import numpy as np
import pandas as pd

from quant.core.symbols import Symbol
from quant.core.types import Order, OrderSide, OrderType
from quant.data.options.black_scholes import black_scholes_greeks


@final
@dataclass(frozen=True, slots=True)
class StraddleLeg:
    """One selected option contract plus the greeks that sized the hedge."""

    instrument: str
    right: str  # "C" | "P"
    strike: float
    expiry: pd.Timestamp
    bid: float
    ask: float
    mark_iv: float
    delta: float


@final
@dataclass(frozen=True, slots=True)
class StraddleSelection:
    """The chosen short straddle and the perp hedge that neutralises its net delta.

    ``hedge_qty`` is in underlying units and SIGNED: positive = buy the perp, negative = sell.
    A short straddle at the money is close to delta-neutral already, so this is normally
    small — but it is not zero, and letting it drift is how a "vol" book quietly becomes a
    directional one."""

    call: StraddleLeg
    put: StraddleLeg
    underlying: float
    contracts: float
    hedge_qty: float
    dte: float


def _dte_years(expiry: pd.Timestamp, now: datetime) -> float:
    seconds = float((expiry - pd.Timestamp(now)).total_seconds())
    return max(seconds / (365.0 * 86400.0), 1e-9)


def select_straddle(
    chain: pd.DataFrame,
    *,
    now: datetime,
    target_dte: float = 7.0,
    dte_tolerance: float = 4.0,
    contracts: float = 1.0,
    max_half_spread_pct: float = 0.10,
) -> StraddleSelection | None:
    """Pick the nearest-ATM call+put at the expiry closest to ``target_dte``.

    ``chain`` is a raw Deribit snapshot (``quant.data.options.deribit_chain`` shape:
    ``instrument/right/strike/expiry/bid/ask/mark_iv/underlying_price``). Returns ``None``
    when nothing tradable is found — an empty chain, no expiry inside the tolerance window, a
    missing side of the straddle, or quotes wider than ``max_half_spread_pct`` of the premium.
    **Returning None is a real outcome, not a failure**: on a thin surface the honest action
    is to not trade, and a selector that always produces something would manufacture fills the
    venue would never have given.

    ``max_half_spread_pct`` is a fraction of the mid PREMIUM (not vol points) because that is
    what the order actually pays; the vol-point view is the research unit and the two are only
    interchangeable at one point on the surface."""
    if chain.empty:
        return None
    df = chain.copy()
    for col in ("bid", "ask", "strike", "underlying_price"):
        if col not in df.columns:
            return None
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df[(df["bid"] > 0) & (df["ask"] > 0) & (df["underlying_price"] > 0)]
    if df.empty:
        return None

    df["expiry"] = pd.to_datetime(df["expiry"], utc=True)
    now_ts = pd.Timestamp(now)
    df["dte"] = (df["expiry"] - now_ts).dt.total_seconds() / 86400.0
    df = df[df["dte"] > 0]
    if df.empty:
        return None

    # expiry closest to target, inside the tolerance window
    expiries = df.groupby("expiry")["dte"].first()
    gap = (expiries - target_dte).abs()
    if gap.min() > dte_tolerance:
        return None
    chosen_expiry = gap.idxmin()
    at_exp = df[df["expiry"] == chosen_expiry]

    underlying = float(at_exp["underlying_price"].median())
    rights = at_exp["right"].astype(str).str.upper().str[0]
    calls, puts = at_exp[rights == "C"], at_exp[rights == "P"]
    if calls.empty or puts.empty:
        return None

    # nearest-ATM strike that EXISTS on both sides — a straddle needs both legs
    common = sorted(set(calls["strike"]) & set(puts["strike"]))
    if not common:
        return None
    strike = min(common, key=lambda k: abs(k - underlying))
    call_row = calls[calls["strike"] == strike].iloc[0]
    put_row = puts[puts["strike"] == strike].iloc[0]

    for row in (call_row, put_row):
        mid = (float(row["bid"]) + float(row["ask"])) / 2.0
        if mid <= 0 or (float(row["ask"]) - float(row["bid"])) / 2.0 > max_half_spread_pct * mid:
            return None  # too wide to sell honestly

    t = _dte_years(pd.Timestamp(chosen_expiry), now)
    legs = []
    for row, right in ((call_row, "C"), (put_row, "P")):
        sigma = float(row.get("mark_iv", float("nan"))) / 100.0
        g = black_scholes_greeks(
            np.array([underlying]),
            np.array([float(row["strike"])]),
            np.array([t]),
            np.array([sigma]),
            is_call=np.array([right == "C"]),
        )
        legs.append(
            StraddleLeg(
                instrument=str(row["instrument"]),
                right=right,
                strike=float(row["strike"]),
                expiry=pd.Timestamp(chosen_expiry),
                bid=float(row["bid"]),
                ask=float(row["ask"]),
                mark_iv=float(row.get("mark_iv", float("nan"))),
                delta=float(g.delta[0]),
            )
        )
    call_leg, put_leg = legs
    # SHORT both legs => the book's delta is the negative of the long-straddle delta; the
    # hedge is whatever offsets it back to zero.
    short_delta = -(call_leg.delta + put_leg.delta) * contracts
    return StraddleSelection(
        call=call_leg,
        put=put_leg,
        underlying=underlying,
        contracts=contracts,
        hedge_qty=-short_delta,
        dte=float((pd.Timestamp(chosen_expiry) - now_ts).total_seconds() / 86400.0),
    )


def straddle_orders(
    selection: StraddleSelection,
    *,
    client_prefix: str,
    perp_symbol: str = "crypto.perp.BTC-PERPETUAL",
    min_hedge_qty: float = 1e-4,
) -> list[Order]:
    """The order set: sell both option legs, then trade the perp that neutralises net delta.

    The hedge is emitted here, in strategy-land, never inside the broker (design spec). A
    hedge smaller than ``min_hedge_qty`` is dropped rather than sent: a dust order pays a full
    spread to move nothing."""
    orders = [
        Order(
            client_id=f"{client_prefix}-{leg.right.lower()}",
            symbol=Symbol.parse(f"crypto.option.{leg.instrument}"),
            side=OrderSide.SELL,
            type=OrderType.MARKET,
            qty=selection.contracts,
        )
        for leg in (selection.call, selection.put)
    ]
    if abs(selection.hedge_qty) >= min_hedge_qty:
        orders.append(
            Order(
                client_id=f"{client_prefix}-hedge",
                symbol=Symbol.parse(perp_symbol),
                side=OrderSide.BUY if selection.hedge_qty > 0 else OrderSide.SELL,
                type=OrderType.MARKET,
                qty=abs(selection.hedge_qty),
            )
        )
    return orders
