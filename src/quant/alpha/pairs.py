"""Cointegration-spread construction for pair trading.

A cointegrated pair (A, B) satisfies log(A) ≈ alpha + beta * log(B) + eps,
where eps is a stationary, mean-reverting residual. Holding $1 long of A
against $beta short of B gives you a position in this residual — a
"pair trade". The PnL of the trade is the spread's return.

This module provides:

  - ``rolling_beta`` — causal estimator of the hedge ratio.
  - ``build_spread_bars`` — wraps two price series into a synthetic
    "bars" frame whose ``close`` is the spread price. Strategies can
    then operate on it through the standard ``Strategy.signals`` API.

We deliberately keep the cointegration test *outside* this module: a
formal Engle-Granger / Johansen statistic is informative but adds a
heavy SciPy dependency and is run at most once per universe selection,
not per backtest bar. The user is expected to have argued for
cointegration on economic grounds (AUD vs NZD risk-currency block,
EUR vs CHF Eurozone block, etc.) before pointing this module at the
pair.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def rolling_beta(
    log_a: pd.Series,
    log_b: pd.Series,
    window: int,
) -> pd.Series:
    """OLS hedge ratio of log_a on log_b over a trailing ``window``-bar
    window, computed causally (each bar's beta uses data strictly
    up to and including that bar; ``shift(1)`` is applied by the
    caller before use).

    Beta_t = Cov(log_a, log_b) / Var(log_b) over [t-window+1, t]. We use
    the closed-form rolling covariance / variance rather than statsmodels
    to keep this dependency-free and vectorised.
    """
    if window < 5:
        raise ValueError(f"beta window must be >= 5, got {window}")
    if not log_a.index.equals(log_b.index):
        raise ValueError("log_a and log_b must share the same index")

    # rolling.cov is unbiased (ddof=1) by default — match that for both
    # cov and var so the ratio is consistent.
    cov = log_a.rolling(window, min_periods=window).cov(log_b)
    var = log_b.rolling(window, min_periods=window).var()
    # Avoid /0 on a flat B (variance = 0). Treat as undefined (NaN).
    safe_var = var.where(var > 0)
    beta = cov / safe_var
    return beta


def build_spread_bars(
    a: pd.Series,
    b: pd.Series,
    beta_window: int = 252,
    *,
    beta_floor: float = 0.1,
    beta_ceiling: float = 10.0,
) -> pd.DataFrame:
    """Construct a residual-spread bars DataFrame for pair trading.

    The spread *level* at bar ``t`` is the additive log-residual

        spread[t] = log(a[t]) - beta_used[t] * log(b[t])

    where ``beta_used[t] = beta[t-1]`` (causally shifted). This is the
    classical Engle-Granger cointegration residual.

    **Why additive log-residual instead of a power-ratio price?**  An
    earlier draft used ``a / b ** beta`` as a "synthetic price". When
    the rolling beta itself drifts (std 0.2-0.4 on G10 FX pairs over
    1-year windows), the synthetic price acquires *spurious jumps* on
    bars where beta changes — even when neither A nor B moved. Those
    jumps drive the mean-reversion strategy systematically the wrong
    direction. The log-residual avoids this: when beta shifts, the
    spread level shifts by ``(beta_new - beta_old) * log(b)``, which
    is small (log-prices are O(0.1)) and economically interpretable
    as "the OLS basis updating". The strategy z-scores this residual
    directly — same logic, no phantom signal.

    The trade PnL is computed separately by the backtester from
    ``close_a``, ``close_b``, and ``beta``. The backtester returns
    ``state * (r_A - beta_used * r_B) - cost`` per bar. The strategy
    sees only the residual series.

    The beta floor / ceiling clip the rolling regression at sensible
    bounds. A beta of 100 or -3 would mean the OLS broke down (e.g.,
    flat B or sign-flip period); clipping prevents one bad window from
    poisoning the spread series. The default range [0.1, 10.0] covers
    every plausible G10 FX or major equity pair we'd consider.

    Args:
        a: price of asset A indexed by tz-aware UTC timestamps.
        b: price of asset B, same index.
        beta_window: trailing OLS window in bars. Default 252 (≈1 year).
        beta_floor / beta_ceiling: hedge ratio sanity bounds.

    Returns:
        DataFrame with columns ``[ts, open, high, low, close, volume,
        close_a, close_b, beta]``. ``close`` is the additive log-residual
        ``log(a) - beta_used * log(b)``.
    """
    if not a.index.equals(b.index):
        raise ValueError("a and b must share the same index")
    if (a <= 0).any() or (b <= 0).any():
        raise ValueError("prices must be strictly positive for log-space hedging")

    log_a = np.log(a.astype(float))
    log_b = np.log(b.astype(float))

    beta = rolling_beta(log_a, log_b, beta_window)
    # Causal shift: beta available at t uses data through t-1, executed at t.
    beta_used = beta.shift(1)
    beta_used = beta_used.clip(lower=beta_floor, upper=beta_ceiling)

    # Log-residual spread. Before warm-up, beta is NaN → spread NaN.
    spread = log_a - beta_used * log_b

    out = pd.DataFrame(
        {
            "ts": a.index,
            "open": spread,
            "high": spread,
            "low": spread,
            "close": spread,
            "volume": 0.0,
            "close_a": a.astype(float),
            "close_b": b.astype(float),
            "beta": beta_used,
        }
    ).reset_index(drop=True)
    return out
