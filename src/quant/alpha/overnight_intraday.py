"""Overnight vs intraday session decomposition — LPS ``tug-of-war'' factors.

Lou-Polk-Skouras (RFS 2019, "A Tug of War: Overnight vs Intraday Expected Returns")
document that the daily bar decomposes into two economically distinct sessions with
*opposite* cross-sectional persistence:

* **Overnight (close[t-1] -> open[t])** — persistence (momentum). Institutional/informed
  order flow arrives after hours; clients that clear only at open drive persistence.
* **Intraday (open[t] -> close[t])** — reversion. Retail liquidity demanders and
  intraday-only clients drive short-lived overreactions that revert by the next close.

The two effects offset in the total (close-to-close) return, so a naive close-to-close
momentum factor sees little signal even when the session-decomposed IC is large - a
finding we replicated on the 90-symbol US baseline (probe: IC(trailing_overnight to
forward_overnight) approx +0.18 at L=252d, IC(same to forward_intraday) approx -0.09,
IC(same to forward_total) approx +0.02). This module exposes the two trailing-session factors and a
composite ``on_id_tug_of_war`` that adds them in the same expected direction — long
stocks with strong recent overnight AND weak recent intraday returns.

Each factor is a strict function of ``open`` and ``close`` panels (columns = tickers,
rows = ts, UTC). No index/target lookahead: the score at row ``t`` uses only bars up to
and including ``t``.  Consumers rebalance monthly (``monthly_long_short``) and the
harness shifts once more before applying to the next bar's return.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.features import cs_zscore


def overnight_returns(open_: pd.DataFrame, close: pd.DataFrame) -> pd.DataFrame:
    """Overnight component of the daily bar: ``open[t] / close[t-1] - 1``.

    The two panels must be aligned on the same date/ticker grid. The first row is
    always NaN (no prior close). ``inf`` from a zero prior close is replaced with NaN
    so a bad print never contaminates a rolling window.
    """
    on = open_ / close.shift(1) - 1.0
    return on.replace([np.inf, -np.inf], np.nan)


def intraday_returns(open_: pd.DataFrame, close: pd.DataFrame) -> pd.DataFrame:
    """Intraday component of the daily bar: ``close[t] / open[t] - 1``."""
    id_ = close / open_ - 1.0
    return id_.replace([np.inf, -np.inf], np.nan)


def trailing_session_score(session_ret: pd.DataFrame, lookback: int) -> pd.DataFrame:
    """Rolling mean of a session return panel over ``lookback`` bars.

    The mean (not sum) keeps the scale stable across lookbacks so callers can
    z-score across lookbacks without a scale bias. Strictly causal — uses only
    bars up to and including the current row.
    """
    if lookback < 1:
        raise ValueError(f"lookback must be >= 1, got {lookback}")
    return session_ret.rolling(lookback, min_periods=lookback).mean()


def tug_of_war_score(
    open_: pd.DataFrame, close: pd.DataFrame, *, lookback: int = 63
) -> pd.DataFrame:
    """The LPS composite: ``z(trailing_overnight) - z(trailing_intraday)``.

    Long stocks with the strongest trailing overnight persistence AND the weakest
    trailing intraday persistence (i.e., ripest for intraday reversal). Both
    components are cross-sectional rank-z-scored per date so they combine on the
    same scale and are robust to single-name outliers.

    Higher score = more attractive on the long side (sign convention matches
    :func:`quant.alpha.cross_section.monthly_long`'s ``ascending=False`` default).
    """
    on = overnight_returns(open_, close)
    id_ = intraday_returns(open_, close)
    on_score = cs_zscore(trailing_session_score(on, lookback))
    id_score = cs_zscore(trailing_session_score(id_, lookback))
    return (on_score - id_score).astype(float)
