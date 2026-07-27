"""Macro indicators — pure, strictly-causal functions on aligned pandas Series.

Every function that produces a *decision input* (the risk score / state) lags
its inputs by one bar (``shift(1)``) and uses only trailing windows, so a value
at ``t`` is knowable at the close of ``t-1`` and acted on no earlier than ``t``.
The raw transforms (``term_spread``, ``variance_risk_premium``, ...) return the
contemporaneous level; the caller (or ``macro_risk_state``) applies the lag.

These are the building blocks for both the cross-market consistency study and
the position overlay, and are meant to be reused as features in larger models."""

from __future__ import annotations

import numpy as np
import pandas as pd


def term_spread(long_yield: pd.Series, short_yield: pd.Series) -> pd.Series:
    """Yield-curve term spread ``long - short`` (e.g. UST10Y - UST3M).

    Negative = inverted curve, the classic recession lead indicator."""
    return long_yield - short_yield


def realized_volatility(
    returns: pd.Series, window: int = 21, periods_per_year: int = 252
) -> pd.Series:
    """Trailing annualized realized volatility from a daily-return series."""
    return returns.rolling(window, min_periods=window // 2).std(ddof=0) * np.sqrt(periods_per_year)


def realized_variance(
    returns: pd.Series, window: int = 21, periods_per_year: int = 252
) -> pd.Series:
    """Trailing annualized realized variance (= realized vol squared)."""
    return realized_volatility(returns, window, periods_per_year) ** 2


def variance_risk_premium(vix: pd.Series, realized_var: pd.Series) -> pd.Series:
    """VRP = implied variance - realized variance.

    ``vix`` is annualized implied vol in percent, so implied variance is
    ``(vix/100)**2``. A large positive VRP means option sellers are paid more
    than subsequently-realized risk — historically a bullish forward signal for
    equities (you are collecting the insurance premium)."""
    implied_var = (vix / 100.0) ** 2
    return implied_var - realized_var


def short_variance_carry(
    returns: pd.Series, implied_vol: pd.Series, *, periods_per_year: int = 365
) -> pd.Series:
    """Daily PnL of a naked 1-day short-variance ("insurance seller") position.

    Each day you *sell* variance at yesterday's implied level and *pay* today's
    realized squared return — the pure variance-risk-premium harvest, stripped of
    any spot delta. Both legs are per-day variance (not annualized):

        pnl(t) = (implied_vol(t-1) / 100) ** 2 / periods_per_year  -  returns(t) ** 2

    ``implied_vol`` is an annualized implied-vol *index* in percent (VIX / DVOL),
    lagged one bar so the premium sold at ``t`` uses only information known at the
    close of ``t-1`` (same causal discipline as the rest of this module). The unit
    is variance (return²) per day; cumulate it for the seller's equity path.

    This is a DIAGNOSTIC of whether the premium exists and how fat its left tail
    is — NOT a tradable backtest: harvesting it for real needs an option chain and
    delta hedging (the crash that pays out here is a real short-gamma loss). A long
    positive drift punctuated by sharp negative spikes is the signature of the
    "collect rent monthly, blow up in a crash" short-vol payoff."""
    implied_daily_var = (implied_vol.shift(1) / 100.0) ** 2 / periods_per_year
    realized_daily = returns.reindex(implied_vol.index) ** 2
    return implied_daily_var - realized_daily


def net_variance_carry(
    returns: pd.Series,
    implied_vol: pd.Series,
    *,
    vol_spread_points: float = 0.0,
    hedge_drag_bps: float = 0.0,
    periods_per_year: int = 365,
) -> pd.Series:
    """:func:`short_variance_carry` with the seller's REAL execution frictions charged.

    The naked carry is an upper bound because it assumes you sell variance AT the mid
    implied level. You do not: you sell options at the bid, and an option bid/ask is quoted
    in **vol points**. Selling a 60-vol straddle with a 2-point spread means you actually
    sell at 59 — and because the premium is quadratic in vol, that haircut bites harder than
    it looks. This charges it where it is actually incurred, on the implied level itself:

        pnl(t) = ((iv(t-1) - vol_spread_points) / 100)² / periods_per_year
                 - returns(t)²  -  hedge_drag

    * ``vol_spread_points`` — HALF the quoted bid/ask in vol points (what a seller gives up
      versus mid). Deribit BTC majors sit around 1-3 points on liquid strikes and widen in
      exactly the stressed tape where the short-vol book is already hurting, so this belongs
      in a sweep, not as one blessed number. A haircut that drives the level below zero
      clamps at zero (you cannot sell negative variance).
    * ``hedge_drag_bps`` — a flat per-day charge (in bps of variance units) standing in for
      delta-rehedging slippage and margin funding. Deliberately crude and separate: it is a
      DIFFERENT cost from the spread and must not hide inside it.

    Sharpe/PSR are scale-invariant, so the honest question this answers — *does the variance
    risk premium survive the cost of actually selling it?* — does not depend on how the book
    is levered. Drawdown does, so report the vol target alongside any drawdown number."""
    level = (implied_vol.shift(1) - float(vol_spread_points)).clip(lower=0.0)
    implied_daily_var = (level / 100.0) ** 2 / periods_per_year
    realized_daily = returns.reindex(implied_vol.index) ** 2
    return implied_daily_var - realized_daily - float(hedge_drag_bps) / 1e4


def macro_vol_forecast(
    returns: pd.Series,
    risk_off: pd.Series,
    *,
    window: int = 21,
    boost: float = 0.5,
    periods_per_year: int = 252,
) -> pd.Series:
    """Forward-aware volatility estimate: trailing realized vol scaled up in risk-off.

    Plain realized-vol targeting is *reactive* — it only shrinks the book after vol
    has already risen. The consistency study showed macro risk-off precedes ~1.5-1.8x
    higher forward vol across markets, so multiplying the trailing estimate by
    ``1 + boost`` while the (causal) macro state is risk-off pre-empts the spike.

    ``risk_off`` is the boolean state (True=risk-off); unknown (NaN) applies no boost.
    Causal: uses only returns up to ``t`` and the already-lagged macro state at ``t``."""
    rv = realized_volatility(returns, window, periods_per_year)
    off = (risk_off.reindex(rv.index) == True).astype(float)  # noqa: E712 — NaN -> 0 (no boost)
    return rv * (1.0 + boost * off)


def credit_spread_proxy(hyg: pd.Series, lqd: pd.Series) -> pd.Series:
    """HY-credit stress proxy = ``log(LQD / HYG)`` on total-return prices.

    Rises when high-yield (HYG) underperforms investment-grade (LQD) — i.e. when
    credit spreads widen. A *proxy*: the true HY option-adjusted spread needs the
    (future) EODHD macro API; this is the tradeable-ETF stand-in, flagged as such
    in the same spirit as the FX realized-carry proxy."""
    return np.log(lqd / hyg)


def vol_term_structure(vix_near: pd.Series, vix_far: pd.Series) -> pd.Series:
    """Volatility term-structure ratio ``far / near`` (e.g. VIX3M / VIX).

    ``> 1`` = contango (the normal, calm state — far-dated implied vol richer than
    near); ``< 1`` = backwardation (near vol spikes above far, a stress tell). This
    is the signal behind VXX/SVXY roll trades. Contemporaneous level; a caller
    lags it (``shift(1)``) before using it as a decision input, same discipline as
    :func:`variance_risk_premium`."""
    return vix_far / vix_near


def rolling_z(series: pd.Series, window: int = 252) -> pd.Series:
    """Trailing z-score: ``(x - rolling_mean) / rolling_std``, leading window NaN."""
    mean = series.rolling(window, min_periods=window // 2).mean()
    std = series.rolling(window, min_periods=window // 2).std(ddof=0)
    return (series - mean) / std.replace(0.0, np.nan)


def macro_risk_off_score(
    term_spread_level: pd.Series,
    vix: pd.Series,
    credit_proxy: pd.Series,
    *,
    vix_window: int = 252,
    credit_window: int = 63,
    vix_z_threshold: float = 1.0,
    credit_z_threshold: float = 1.0,
) -> pd.Series:
    """Composite risk-off score in [0, 1] = mean of three causal risk-off flags.

    All three sub-signals are lagged one bar before being combined:

    1. **curve inverted** — ``term_spread < 0``
    2. **VIX elevated** — trailing z-score of VIX above ``vix_z_threshold``
    3. **credit widening** — trailing z-score of the credit proxy above
       ``credit_z_threshold``

    0 = full risk-on (none firing), 1 = full risk-off (all three firing)."""
    spread_lag = term_spread_level.shift(1)
    vix_lag = vix.shift(1)
    credit_lag = credit_proxy.shift(1)

    inverted = (spread_lag < 0).astype(float)
    vix_hot = (rolling_z(vix_lag, vix_window) > vix_z_threshold).astype(float)
    credit_wide = (rolling_z(credit_lag, credit_window) > credit_z_threshold).astype(float)

    flags = pd.concat([inverted, vix_hot, credit_wide], axis=1)
    # Require the adaptive z-scores to have warmed up before scoring.
    warm = rolling_z(vix_lag, vix_window).notna()
    score = flags.mean(axis=1)
    return score.where(warm)


def macro_risk_state(
    term_spread_level: pd.Series,
    vix: pd.Series,
    credit_proxy: pd.Series,
    *,
    threshold: float = 0.5,
    **kwargs: float | int,
) -> pd.Series:
    """Boolean risk-on state: ``True`` when the risk-off score is below ``threshold``.

    Extra kwargs pass through to :func:`macro_risk_off_score`. Causal by
    construction (the score lags all inputs)."""
    score = macro_risk_off_score(term_spread_level, vix, credit_proxy, **kwargs)  # type: ignore[arg-type]
    return (score < threshold).where(score.notna())
