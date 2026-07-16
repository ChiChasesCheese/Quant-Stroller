"""All-weather book assembly: causal risk parity + vol targeting + the λ monitor.

The all-weather layer sits ABOVE strategies: it takes periodic return series of
*sleeves* (a duration proxy, an equity beta, a timed factor book, ...) and
produces one risk-balanced, vol-targeted book. Everything is causal — the weight
and leverage applied over period ``t`` are computed from data through ``t-1``.

Three pieces, deliberately small:

* :func:`causal_risk_parity` — full risk-parity weights (via
  :func:`quant.portfolio.construction.risk_parity`) from the trailing covariance,
  re-estimated every ``rebalance`` periods and held in between.
* :func:`vol_target_scale` — the classic vol-target leverage
  ``target / realized_vol_{t-1}`` with a hard cap.
* :func:`lambda_flip_rate` — the λ-instability monitor discovered in the
  factor-timing study: the fraction of λ re-picks that changed value. A high
  flip rate means the validation sample cannot identify the shrinkage level —
  an actionable "don't trust the timing layer here" signal.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from quant.portfolio.construction import risk_parity


def causal_risk_parity(
    returns: pd.DataFrame,
    *,
    lookback: int,
    rebalance: int,
) -> pd.DataFrame:
    """Risk-parity capital weights, causal and periodically re-estimated.

    The weight row applied over period ``t`` is computed from the covariance of
    the ``lookback`` periods ENDING at ``t-1``, re-estimated every ``rebalance``
    periods and held constant in between. Rows without enough history are NaN.
    Sleeves must share the index; leading NaNs simply delay the start (the
    covariance window requires ``lookback`` complete rows)."""
    idx = returns.index
    weights = pd.DataFrame(np.nan, index=idx, columns=returns.columns)
    if len(returns.columns) == 1:
        first = returns.dropna().index
        if len(first) > int(lookback):
            weights.loc[first[int(lookback) :], returns.columns[0]] = 1.0
        return weights

    current: pd.Series | None = None
    since_rebalance = 0
    for i in range(len(idx)):
        window = returns.iloc[max(0, i - int(lookback)) : i].dropna()
        if len(window) < int(lookback):
            current = None
            since_rebalance = 0
            continue
        if current is None or since_rebalance >= int(rebalance):
            cov = window.cov()
            current = risk_parity(cov)
            since_rebalance = 0
        weights.iloc[i] = current
        since_rebalance += 1
    return weights


def vol_target_scale(
    returns: pd.Series,
    *,
    target_vol: float,
    lookback: int,
    ppy: int,
    max_leverage: float = 3.0,
) -> pd.Series:
    """Causal vol-target leverage: ``clip(target / realized_vol_{through t-1}, cap)``."""
    realized = returns.rolling(int(lookback)).std().shift(1) * np.sqrt(ppy)
    lev = (target_vol / realized).clip(upper=max_leverage)
    return lev.rename("leverage")


def lambda_flip_rate(chosen: pd.Series) -> float:
    """Fraction of λ re-picks that changed value (0 = rock stable, 1 = coin flip).

    Reads :attr:`quant.factortiming.timing.TimingResult.chosen_lambda`. High flip
    rates flag that the validation window cannot identify λ — treat the timing
    layer's output as noise and fall back to the static book."""
    vals = chosen.dropna()
    if len(vals) < 2:
        return 0.0
    return float((vals.diff().dropna().abs() > 0).mean())


@dataclass(frozen=True)
class AllWeatherResult:
    weights: pd.DataFrame  # capital weights applied over each period (causal)
    book_returns: pd.Series  # risk-parity book, pre vol-target
    leverage: pd.Series  # causal vol-target leverage
    scaled_returns: pd.Series  # the final all-weather book
    ppy: int = field(repr=False, default=12)

    def summary(self) -> dict[str, float]:
        r = self.scaled_returns.dropna()
        eq = (1.0 + r).cumprod()
        dd = float((eq / eq.cummax() - 1.0).min())
        sd = float(r.std())
        return {
            "sharpe": float(r.mean() / sd * np.sqrt(self.ppy)) if sd > 0 else float("nan"),
            "ann_ret_pct": float(r.mean() * self.ppy * 100),
            "ann_vol_pct": float(sd * np.sqrt(self.ppy) * 100),
            "max_drawdown_pct": dd * 100,
            "avg_leverage": float(self.leverage.reindex(r.index).mean()),
            "n_periods": float(len(r)),
        }


def all_weather_book(
    sleeves: pd.DataFrame,
    *,
    rp_lookback: int,
    rebalance: int,
    target_vol: float,
    vol_lookback: int,
    ppy: int,
    max_leverage: float = 3.0,
) -> AllWeatherResult:
    """Assemble the all-weather book: risk parity across sleeves, then vol-target it.

    ``sleeves`` is a ``date x sleeve`` panel of periodic returns. The book return
    over ``t`` uses weights estimated through ``t-1``; the vol-target leverage over
    ``t`` uses the book's realized vol through ``t-1``. Nothing peeks forward."""
    weights = causal_risk_parity(sleeves, lookback=rp_lookback, rebalance=rebalance)
    book = (weights * sleeves).sum(axis=1, min_count=1)
    # A period is bookable only when the weights are live AND every sleeve printed a
    # return — a sleeve going dark mid-series must NOT be silently booked at zero.
    book = book.where(weights.notna().all(axis=1) & sleeves.notna().all(axis=1))
    lev = vol_target_scale(
        book, target_vol=target_vol, lookback=vol_lookback, ppy=ppy, max_leverage=max_leverage
    )
    scaled = (book * lev).rename("all_weather")
    return AllWeatherResult(
        weights=weights, book_returns=book, leverage=lev, scaled_returns=scaled, ppy=ppy
    )
