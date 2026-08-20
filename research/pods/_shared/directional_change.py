"""Directional Change (DC) — event-based, intrinsic-time price sampling.

Instead of sampling on the clock (every day/minute), DC records a point only when price
reverses by more than a threshold theta from the running extreme. This splits the series
into alternating up/down trend segments separated by confirmed DC events; each segment is a
DC part (the theta move that confirms the reversal) plus an overshoot (OS) continuation. The
empirical scaling law is `mean overshoot ≈ theta` — i.e. after a reversal is *confirmed*,
price tends to run another ~theta in the new direction, which is the tradeable edge.

Causality note: an extreme (high/low) is only known to be an extreme in hindsight, so the
trend signal flips at the CONFIRMATION bar (where price has moved theta from the extreme),
never at the extreme bar itself — otherwise it would peek at the future. `dc_trend` encodes
exactly that, so it survives the truncation/lookahead gate. Source: Olsen et al. (FX HFT)."""

from __future__ import annotations

import numpy as np
import pandas as pd

_COLS = ["confirm_time", "extreme_time", "extreme_price", "confirm_price", "new_trend"]


def dc_events(prices: pd.Series, theta: float) -> pd.DataFrame:
    """Confirmed directional-change events. `new_trend` is +1 (upturn) or -1 (downturn);
    `extreme_*` is the high/low that ended the prior trend; `confirm_*` is where the theta
    move was completed (the bar the event becomes known)."""
    p = prices.dropna()
    if len(p) < 2 or theta <= 0:
        return pd.DataFrame(columns=_COLS)

    mode = "up"  # assume an initial uptrend; the first event re-anchors regardless
    ext_t, ext_p = p.index[0], float(p.iloc[0])
    events: list[dict[str, object]] = []
    for t, raw in p.items():
        price = float(raw)
        if mode == "up":
            if price > ext_p:
                ext_t, ext_p = t, price
            elif price <= ext_p * (1.0 - theta):
                events.append(
                    {
                        "confirm_time": t,
                        "extreme_time": ext_t,
                        "extreme_price": ext_p,
                        "confirm_price": price,
                        "new_trend": -1,
                    }
                )
                mode, ext_t, ext_p = "down", t, price
        else:
            if price < ext_p:
                ext_t, ext_p = t, price
            elif price >= ext_p * (1.0 + theta):
                events.append(
                    {
                        "confirm_time": t,
                        "extreme_time": ext_t,
                        "extreme_price": ext_p,
                        "confirm_price": price,
                        "new_trend": 1,
                    }
                )
                mode, ext_t, ext_p = "up", t, price
    return pd.DataFrame(events, columns=_COLS)


def dc_trend(prices: pd.Series, theta: float) -> pd.Series:
    """Causal trend-following position (+1/-1, 0 before the first confirmation): the new
    trend of the most recent event, held from its CONFIRMATION bar forward."""
    pos = pd.Series(0.0, index=prices.index)
    ev = dc_events(prices, theta)
    for _, e in ev.iterrows():
        pos.loc[e["confirm_time"] :] = float(e["new_trend"])
    return pos


def overshoot_ratio(prices: pd.Series, theta: float) -> float:
    """Mean overshoot magnitude divided by theta — the scaling law predicts ≈ 1.0. Overshoot
    = the move from one event's confirmation price to the next event's extreme price."""
    ev = dc_events(prices, theta)
    if len(ev) < 2:
        return float("nan")
    os = [
        abs(float(ev.iloc[i]["extreme_price"]) / float(ev.iloc[i - 1]["confirm_price"]) - 1.0)
        for i in range(1, len(ev))
    ]
    return float(np.mean(os) / theta)
