"""Deribit crypto options -> the existing variance-harvest simulator (qs-cob4).

:mod:`quant.alpha.cn_option_variance` already owns the hard part: a causal, daily,
delta-hedged short-option book with exchange margin, roll logic, moneyness-scaled spreads
and ruin reporting (:func:`~quant.alpha.cn_option_variance.simulate_variance_harvest`). That
simulator is venue-agnostic — it consumes a tidy chain frame, a spot series, a
:class:`~quant.alpha.cn_option_variance.MarginRule` and an
:class:`~quant.alpha.cn_option_variance.OptionCostTier`. This module is the **thin Deribit
adapter** into it, not a second simulator.

Why this structure and not variance carry. The measured chain says the variance-swap
replication is not tradable: the full strip needs the wings, and short-dated 5-15% OTM
strikes quote a ~36 vol-point half-spread. What *is* tradable is a short ATM straddle with a
perp delta hedge — a path-dependent, gamma-weighted payoff that
:func:`quant.macro.indicators.net_variance_carry` (a per-day variance difference) cannot
represent. Hence: reuse the real book simulator, feed it real chain rows.

Three venue facts this adapter encodes:

* **Premium is coin-denominated.** Deribit BTC/ETH options quote and settle in the base coin
  (a 0.0038 BTC put, not $248). A USD book must multiply by the underlying, or it will look
  like the seller collects nothing.
* **Margin.** Deribit's short-option initial margin is
  ``premium + max(15% - OTM/underlying, 10%) x underlying`` — the same
  ``premium + max(pct*S - OTM, floor*S)`` shape the CN rule object already models, with the
  floor priced off spot and no cash-secured cap (crypto options are cash/coin settled).
* **Contract size 1.** One Deribit BTC option is on 1 BTC, so ``unit = 1`` (contrast the
  10 000-share CN ETF contract). It comes from the venue payload, never assumed.

Costs are **measured, never assumed**: :func:`measure_spread_tier` fits the tier's
ATM/max/slope spread parameters to real quoted bid/ask on the chain itself.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.cn_option_variance import MarginRule, OptionCostTier
from quant.data.options.black_scholes import black_scholes_greeks

#: Columns :func:`~quant.alpha.cn_option_variance.simulate_variance_harvest` reads.
HARVEST_CHAIN_COLUMNS = [
    "date",
    "code",
    "right",
    "strike",
    "unit",
    "expiry",
    "last_trade",
    "settle",
    "open_interest",
    "spot",
    "ttm",
    "iv",
    "delta",
    "moneyness",
]

#: Deribit BTC/ETH options: ``premium + max(15% - OTM/underlying, 10%) x underlying``.
#: Floor is priced off spot (not strike) and there is no cash-secured cap on short puts —
#: crypto options settle in coin/cash, so the CN "you could be assigned the shares" cap
#: does not apply.
DERIBIT_MARGIN = MarginRule(
    "deribit", spot_pct=0.15, floor_pct=0.10, put_floor_on_strike=False, cap_put_at_strike=False
)

#: Deribit taker fee per option contract, in base coin (0.03% of the underlying, and the
#: venue also caps it at 12.5% of premium — the cap is NOT modelled, so this is the
#: conservative side).
DERIBIT_TAKER_COIN = 0.0003

#: Perp delta-hedge cost, single side, bps of hedged notional. Deribit perp taker is 5 bps;
#: the rest is spread/impact on a market order.
DERIBIT_HEDGE_BPS = 10.0


def deribit_harvest_chain(snapshots: pd.DataFrame) -> pd.DataFrame:
    """Deribit chain snapshots -> the tidy chain the harvest simulator consumes.

    ``snapshots`` is one or more :func:`quant.data.options.deribit_chain.parse_chain_snapshot`
    frames concatenated (typically a whole day, or many days, from
    :class:`~quant.data.options.deribit_chain.DeribitOptionChainStore`). The simulator steps
    **daily**, so intraday snapshots are collapsed to the last observation per contract per
    UTC day — the closest thing the venue gives to a settle.

    Rows without a usable mark, underlying, or a strictly positive time to expiry are dropped
    (an expired or unpriced contract has nothing to simulate). Empty input yields an empty
    frame with the contract columns, never a raise.
    """
    if snapshots.empty:
        return pd.DataFrame(columns=HARVEST_CHAIN_COLUMNS)

    df = snapshots.copy()
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    df["expiry"] = pd.to_datetime(df["expiry"], utc=True)
    df = df.dropna(subset=["mark_price", "underlying_price", "mark_iv", "strike", "expiry"])
    df = df[(df["mark_price"] > 0) & (df["underlying_price"] > 0)]
    if df.empty:
        return pd.DataFrame(columns=HARVEST_CHAIN_COLUMNS)

    df["date"] = df["ts"].dt.normalize()
    # last observation of the day wins (the daily "settle" proxy)
    df = df.sort_values("ts").drop_duplicates(subset=["date", "instrument"], keep="last")

    ttm = (df["expiry"] - df["ts"]).dt.total_seconds() / (365.0 * 24 * 3600)
    df = df[ttm > 0]
    ttm = ttm[ttm > 0]
    if df.empty:
        return pd.DataFrame(columns=HARVEST_CHAIN_COLUMNS)

    iv = df["mark_iv"].to_numpy(float) / 100.0  # venue ships percent, simulator wants fraction
    spot = df["underlying_price"].to_numpy(float)
    strike = df["strike"].to_numpy(float)
    is_call = (df["right"] == "C").to_numpy(bool)
    greeks = black_scholes_greeks(spot, strike, ttm.to_numpy(float), iv, is_call=is_call, r=0.0)

    out = pd.DataFrame(
        {
            "date": df["date"].to_numpy(),
            "code": df["instrument"].to_numpy(),
            "right": df["right"].to_numpy(),
            "strike": strike,
            # Deribit BTC/ETH options are on 1 coin; take the venue's own field, don't assume.
            "unit": df["contract_size"].fillna(1.0).to_numpy(float),
            "expiry": df["expiry"].to_numpy(),
            # Deribit options trade right up to settlement — no separate last-trade date.
            "last_trade": df["expiry"].to_numpy(),
            # coin-denominated premium -> quote currency
            "settle": df["mark_price"].to_numpy(float) * spot,
            "open_interest": df["open_interest"].fillna(0.0).to_numpy(float),
            "spot": spot,
            "ttm": ttm.to_numpy(float),
            "iv": iv,
            "delta": greeks.delta,
            "moneyness": np.log(strike / spot),
        }
    )
    return out.sort_values(["date", "expiry", "strike", "right"]).reset_index(drop=True)


def measure_spread_tier(
    snapshots: pd.DataFrame,
    *,
    name: str = "deribit_measured",
    atm_band: float = 0.05,
    max_quantile: float = 0.90,
) -> OptionCostTier:
    """Fit an :class:`OptionCostTier` to the chain's own quoted bid/ask.

    The simulator charges spread as a *fraction of premium*, scaled by moneyness:
    ``clip(atm_spread_pct + moneyness_slope*|ln(K/S)|, atm, max_spread_pct)``. This measures
    those three numbers instead of inventing them:

    * ``atm_spread_pct`` — median half-spread / mark for strikes inside ``atm_band`` of spot;
    * ``max_spread_pct`` — the ``max_quantile`` of half-spread / mark across the whole chain
      (the wings, where a strangle seller would live, are brutally wide on crypto);
    * ``moneyness_slope`` — least-squares slope of half-spread/mark against ``|ln(K/S)|``.

    Only two-sided quotes count. A missing bid is an *absent* quote, not a zero spread;
    including those rows would deflate the estimate — precisely the direction that flatters
    a seller. Falls back to the venue-typical shape when there is nothing to fit.
    """
    df = snapshots.dropna(subset=["bid", "ask", "mark_price", "underlying_price", "strike"]).copy()
    df = df[(df["ask"] > df["bid"]) & (df["mark_price"] > 0)]
    if df.empty:
        return OptionCostTier(name, DERIBIT_TAKER_COIN, 0.05, 0.30, 1.0, DERIBIT_HEDGE_BPS)

    half = (df["ask"] - df["bid"]) / 2.0
    rel = (half / df["mark_price"]).to_numpy(float)
    m = np.abs(np.log(df["strike"].to_numpy(float) / df["underlying_price"].to_numpy(float)))

    atm_mask = m <= atm_band
    atm = float(np.median(rel[atm_mask])) if atm_mask.any() else float(np.median(rel))
    widest = float(np.quantile(rel, max_quantile))
    slope = 0.0
    if len(rel) >= 3 and float(np.ptp(m)) > 1e-9:
        slope = float(max(0.0, np.polyfit(m, rel, 1)[0]))
    return OptionCostTier(
        name=name,
        per_contract_fee=DERIBIT_TAKER_COIN,
        atm_spread_pct=atm,
        max_spread_pct=max(widest, atm),
        moneyness_slope=slope,
        hedge_bps=DERIBIT_HEDGE_BPS,
    )
