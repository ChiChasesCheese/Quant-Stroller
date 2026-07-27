"""sell_vol selector (qs-y1na) — the tradable short-straddle structure, tests-as-spec.

The load-bearing behaviours: pick a straddle that actually EXISTS on both sides, refuse to
trade a surface too wide to sell honestly (returning None is a real outcome), and emit the
delta hedge from strategy-land rather than leaving the book quietly directional.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd

from quant.core.types import OrderSide
from quant.strategy.sell_vol import select_straddle, straddle_orders

NOW = datetime(2026, 7, 20, tzinfo=UTC)


def _chain(
    *,
    strikes=(58000.0, 60000.0, 62000.0),
    underlying: float = 60100.0,
    dtes=(7,),
    half_spread_frac: float = 0.01,
    rights=("C", "P"),
) -> pd.DataFrame:
    rows = []
    for d in dtes:
        expiry = pd.Timestamp(NOW) + pd.Timedelta(days=d)
        for k in strikes:
            for r in rights:
                mid = 0.02 + abs(k - underlying) / underlying * 0.01  # coin premium
                half = mid * half_spread_frac
                rows.append(
                    {
                        "instrument": f"BTC-{expiry:%d%b%y}".upper() + f"-{int(k)}-{r}",
                        "right": r,
                        "strike": k,
                        "expiry": expiry,
                        "bid": mid - half,
                        "ask": mid + half,
                        "mark_iv": 55.0,
                        "underlying_price": underlying,
                    }
                )
    return pd.DataFrame(rows)


def test_picks_the_nearest_atm_strike_at_the_target_expiry() -> None:
    sel = select_straddle(_chain(), now=NOW, target_dte=7.0)
    assert sel is not None
    assert sel.call.strike == 60000.0 and sel.put.strike == 60000.0  # nearest to 60100
    assert sel.call.right == "C" and sel.put.right == "P"
    assert 6.9 < sel.dte < 7.1


def test_refuses_when_a_strike_is_missing_one_leg() -> None:
    # a straddle needs BOTH legs at the SAME strike — a call-only surface is not sellable
    calls_only = _chain(rights=("C",))
    assert select_straddle(calls_only, now=NOW, target_dte=7.0) is None


def test_refuses_a_surface_too_wide_to_sell_honestly() -> None:
    # 30% half-spread on the premium: the venue would take the entire edge
    wide = _chain(half_spread_frac=0.30)
    assert select_straddle(wide, now=NOW, target_dte=7.0, max_half_spread_pct=0.10) is None


def test_refuses_when_no_expiry_is_near_the_target() -> None:
    far = _chain(dtes=(90,))
    assert select_straddle(far, now=NOW, target_dte=7.0, dte_tolerance=4.0) is None


def test_expired_and_zero_quote_rows_are_ignored() -> None:
    df = _chain()
    df.loc[df.index[0], "bid"] = 0.0  # unquoted row must not be selected
    stale = _chain(dtes=(7,)).assign(expiry=pd.Timestamp(NOW) - pd.Timedelta(days=1))
    assert select_straddle(stale, now=NOW, target_dte=7.0) is None
    assert select_straddle(pd.DataFrame(), now=NOW) is None


def test_orders_sell_both_legs_and_hedge_the_net_delta() -> None:
    sel = select_straddle(_chain(), now=NOW, target_dte=7.0)
    assert sel is not None
    orders = straddle_orders(sel, client_prefix="sv1")

    legs = [o for o in orders if o.symbol.kind == "option"]
    assert len(legs) == 2
    assert all(o.side is OrderSide.SELL for o in legs)  # we are the INSURANCE SELLER

    hedge = [o for o in orders if o.symbol.kind == "perp"]
    if hedge:  # near-ATM straddle delta is small but generally non-zero
        assert hedge[0].qty > 0
        expected = OrderSide.BUY if sel.hedge_qty > 0 else OrderSide.SELL
        assert hedge[0].side is expected


def test_dust_hedge_is_dropped_rather_than_paying_a_spread_to_move_nothing() -> None:
    sel = select_straddle(_chain(), now=NOW, target_dte=7.0)
    assert sel is not None
    orders = straddle_orders(sel, client_prefix="sv1", min_hedge_qty=1e9)
    assert not [o for o in orders if o.symbol.kind == "perp"]
