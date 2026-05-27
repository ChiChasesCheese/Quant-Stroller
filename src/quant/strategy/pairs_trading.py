"""Cointegration pairs trading (Engle-Granger), traded as z-score mean
reversion on a market-neutral spread.

Economic thesis
---------------
Two securities driven by the same economic factor (Coke / Pepsi, Exxon /
Chevron, Visa / Mastercard) wander together. Their *prices* are each a
random walk — individually non-stationary — but a particular linear
combination of them, the **spread**, is stationary: it oscillates around a
stable mean. That is the definition of cointegration (Engle & Granger,
1987, "Co-integration and Error Correction"). When the spread is stretched
unusually wide, the relationship is expected to snap back, so we buy the
cheap leg and short the rich leg and wait for convergence. The trade is
*dollar-neutral*: long $1 of A, short $beta of B. Its P&L depends only on
the spread, not on the level of the market.

References
----------
  - Engle & Granger (1987): cointegration and the error-correction
    representation — the statistical bedrock of the trade.
  - Gatev, Goetzmann & Rouwenhorst (2006), "Pairs Trading: Performance of
    a Relative-Value Arbitrage Rule" — documents ~11%/yr from a simple
    distance rule on US equities 1962-2002, with returns *uncorrelated*
    with the market. That market-neutrality is the whole point here.
  - Vidyamurthy (2004), "Pairs Trading: Quantitative Methods and Analysis"
    — the cointegration (vs. distance) formulation used below.

Why this complements the existing book
--------------------------------------
Every other strategy in this repo is *long-biased*: SMA crossover,
Donchian trend-following, cross-sectional / dual / top-k momentum, the
risk-parity family, even regime-conditioned Bollinger reversion. They all
make money when their assets go up and lose when markets fall together.
A dollar-neutral pairs trade has, by construction, near-zero market beta:
the long and short legs cancel. Its return stream is mechanically almost
uncorrelated with a long-only book, so even a moderate stand-alone Sharpe
earns its slot through diversification — and it is one of the few things
that can be *positive* in a broad bear market, when every long-only sleeve
bleeds.

The hedge ratio must be a *long-run* coefficient
------------------------------------------------
Cointegration is a property of the levels over the long run. The hedge
ratio that removes the common stochastic trend is therefore the
**static** Engle-Granger regression coefficient, estimated once on a
training window and then frozen. A short *rolling* OLS beta does **not**
work: over a 60-day window the regression is dominated by within-window
co-movement and returns a coefficient far from the true cointegrating
vector, leaving the common random walk in the "spread" — which then
trends instead of reverting. (This module previously shipped a rolling
beta; it was empirically anti-predictive and was removed.) So the spread
here is the regression *residual* with frozen ``alpha`` / ``beta``;
freezing them on train-only data is also what keeps the out-of-sample
test honest.

What this module provides
-------------------------
1. ``engle_granger`` — the two-step cointegration screen: static OLS
   (``price_a = alpha + beta*price_b + resid``) plus a Dickey-Fuller t-stat
   on the residual. Returns ``(alpha, beta, tstat)``. Fit it on a *training*
   window to both decide whether a pair is tradeable (t-stat below the
   residual-based critical value) and obtain the frozen hedge coefficients.
2. ``build_spread`` — construct the residual spread series from two price
   series given frozen ``alpha`` / ``beta``. Each point depends only on the
   contemporaneous prices and the (train-fitted) coefficients, so it is
   trivially causal.
3. ``PairsTrading`` — the ``Strategy`` itself. It consumes a single
   pre-built spread series (as ``bars['close']``) and emits long/short
   entry & exit events from the rolling z-score. Keeping the strategy a
   pure function of one stationary series makes the causality contract
   trivial to test (truncation invariance) and lets the same band logic
   trade any mean-reverting series, not just an equity pair.

Signal construction
--------------------
With ``z_t = (spread_t - mean_{t-1}) / std_{t-1}`` (rolling stats shifted by
one bar so today's spread is not inside the window it is judged against):

  - enter **long the spread** (long A / short B) when ``z <= -entry_z``
  - enter **short the spread** (short A / long B) when ``z >= +entry_z``
  - exit toward the mean when ``|z| <= exit_z``
  - hard stop when ``|z| >= stop_z`` (the relationship may have broken;
    cut the loser rather than ride a de-cointegrated pair). ``stop_z = 0``
    disables the stop.

The state is path-dependent (today's position depends on yesterday's), so
the ±1/0 state is produced by a single O(n) scan — the same pattern as the
Donchian state machine in ``trend_following.py`` and the time-stop in
``bb_reversion.py``.

What is intentionally *not* here
--------------------------------
- The dollar-neutral two-leg P&L. The ``Strategy`` ABC and the bundled
  ``VBTEngine`` are single-asset long/flat; a long/short two-leg portfolio
  is computed in the research backtest harness, which has both legs'
  returns and the hedge ratio. The strategy's job is the *signal*.
- Kalman-filtered dynamic hedge ratios. A periodically re-estimated static
  beta is the textbook choice for daily equity pairs; a Kalman filter would
  adapt faster but adds state and tuning that this horizon does not need.
- Intraday / cross-sectional ranking of many pairs. One spread in, one
  signal out. Portfolio construction across pairs lives one layer up.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


def engle_granger(
    close_a: pd.Series, close_b: pd.Series, use_log: bool = True
) -> tuple[float, float, float]:
    """Engle-Granger two-step cointegration screen (static, full-sample of the
    series passed in — so call it on a *training* window).

    Step 1: OLS ``price_a = alpha + beta * price_b + resid``.
    Step 2: Dickey-Fuller regression on the residual,
            ``d_resid_t = rho * resid_{t-1} + e_t``; return the t-stat of
            ``rho``. A large-negative t-stat means the residual is mean
            reverting (stationary) → the pair is cointegrated.

    Args:
        close_a, close_b: price series (same length, >= 4 finite rows).
        use_log: regress in log space (recommended).

    Returns:
        ``(alpha, beta, df_tstat)``. ``alpha`` / ``beta`` are the frozen
        cointegrating coefficients for :func:`build_spread`; more-negative
        ``df_tstat`` = stronger cointegration (common 5% residual-based
        critical value ~ -3.34).
    """
    a = close_a.astype(float).to_numpy()
    b = close_b.astype(float).to_numpy()
    mask = np.isfinite(a) & np.isfinite(b)
    a, b = a[mask], b[mask]
    if len(a) < 4:
        return (float("nan"), float("nan"), float("nan"))
    if use_log:
        a, b = np.log(a), np.log(b)
    # Step 1: static OLS with intercept.
    xmat = np.column_stack([np.ones_like(b), b])
    coef, *_ = np.linalg.lstsq(xmat, a, rcond=None)
    alpha, beta = float(coef[0]), float(coef[1])
    resid = a - (alpha + beta * b)
    # Step 2: Dickey-Fuller (no constant, no trend, no lags).
    lag = resid[:-1]
    dresid = np.diff(resid)
    if len(lag) < 2 or np.allclose(lag.var(), 0.0):
        return (alpha, beta, float("nan"))
    denom = float((lag**2).sum())
    if denom == 0.0:
        return (alpha, beta, float("nan"))
    rho = float((lag * dresid).sum() / denom)
    e = dresid - rho * lag
    dof = len(dresid) - 1
    if dof <= 0:
        return (alpha, beta, float("nan"))
    sigma2 = float((e**2).sum() / dof)
    se = float(np.sqrt(sigma2 / denom)) if sigma2 > 0 and denom > 0 else float("nan")
    tstat = rho / se if se and np.isfinite(se) and se > 0 else float("nan")
    return (alpha, beta, float(tstat))


def build_spread(
    close_a: pd.Series,
    close_b: pd.Series,
    beta: float,
    alpha: float = 0.0,
    use_log: bool = True,
) -> pd.DataFrame:
    """Build the (stationary) residual spread from two price series given the
    frozen cointegrating coefficients.

    ``spread_t = price_a_t - (alpha + beta * price_b_t)`` (prices in log space
    by default, which makes ``beta`` a unitless elasticity and the spread
    additive in returns). Each point uses only the contemporaneous prices and
    the supplied (train-fitted) coefficients, so the construction is causal —
    truncating the input leaves earlier spread values unchanged.

    Args:
        close_a: price series of leg A (held long when the spread is cheap).
        close_b: price series of leg B (the hedge leg).
        beta: frozen hedge ratio, e.g. from :func:`engle_granger` on train.
        alpha: frozen intercept of the cointegrating regression.
        use_log: operate on ``log(price)`` (recommended) vs. raw price.

    Returns:
        DataFrame with columns ``[ts, open, high, low, close, volume]`` where
        ``close`` is the spread and OHLC are all set equal to it (a daily-bar
        spread has no meaningful intrabar structure); ``volume`` is 0.
    """
    if len(close_a) != len(close_b):
        raise ValueError(
            f"close_a and close_b must be equal length, got {len(close_a)} and {len(close_b)}"
        )
    a = close_a.astype(float).reset_index(drop=True)
    b = close_b.astype(float).reset_index(drop=True)
    pa = np.log(a) if use_log else a
    pb = np.log(b) if use_log else b
    spread = pa - (alpha + beta * pb)
    idx = pd.RangeIndex(len(a))
    return pd.DataFrame(
        {
            "ts": idx,
            "open": spread,
            "high": spread,
            "low": spread,
            "close": spread,
            "volume": 0.0,
        }
    ).reset_index(drop=True)


class PairsTrading(Strategy):
    """Z-score mean reversion on a (cointegrated) spread series.

    ``signals(bars)`` reads ``bars['close']`` as the spread. Long the spread
    when it is cheap (z below ``-entry_z``), short when rich (z above
    ``+entry_z``), flatten near the mean (``|z| <= exit_z``) or on a blowout
    (``|z| >= stop_z``).
    """

    def __init__(
        self,
        lookback: int = 60,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        stop_z: float = 4.0,
    ) -> None:
        """
        Args:
            lookback: rolling window for the spread's z-score mean and stdev.
            entry_z: absolute z-score at which a new position is opened.
            exit_z: absolute z-score at/under which an open position is
                closed (take-profit toward the mean). Must be < entry_z.
            stop_z: absolute z-score at/over which an open position is
                stopped out (the spread kept diverging — the relationship may
                have broken). Must be > entry_z, or 0 to disable the stop.
        """
        if lookback < 2:
            raise ValueError(f"lookback must be >= 2, got {lookback}")
        if entry_z <= 0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0:
            raise ValueError(f"exit_z must be >= 0, got {exit_z}")
        if exit_z >= entry_z:
            raise ValueError(f"exit_z ({exit_z}) must be < entry_z ({entry_z})")
        if stop_z != 0 and stop_z <= entry_z:
            raise ValueError(f"stop_z ({stop_z}) must be > entry_z ({entry_z}) or 0 to disable")
        self.lookback = int(lookback)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.stop_z = float(stop_z)
        self.name = f"pairs_{lookback}_e{entry_z:g}_x{exit_z:g}_s{stop_z:g}"

    def zscore(self, spread: pd.Series) -> pd.Series:
        """Causal rolling z-score of the spread. Rolling mean/std are shifted
        one bar so the current spread is never inside the window judging it."""
        s = spread.astype(float).reset_index(drop=True)
        mu = s.rolling(self.lookback).mean().shift(1)
        sd = s.rolling(self.lookback).std(ddof=0).shift(1)
        return (s - mu) / sd.replace(0.0, np.nan)

    def signals(self, bars: pd.DataFrame) -> Signal:
        spread = bars["close"].astype(float).reset_index(drop=True)
        n = len(spread)
        z = self.zscore(spread).to_numpy()

        # Path-dependent state in {-1, 0, +1}: long spread / flat / short
        # spread. Single O(n) scan — the only non-vectorized part, mandated
        # by the entry/exit/stop interaction.
        state = np.zeros(n, dtype=float)
        cur = 0.0
        use_stop = self.stop_z != 0.0
        for t in range(n):
            zt = z[t]
            if not np.isfinite(zt):
                state[t] = cur
                continue
            if cur == 0.0:
                if zt <= -self.entry_z:
                    cur = 1.0
                elif zt >= self.entry_z:
                    cur = -1.0
            elif cur == 1.0:  # long the spread; exit when z recovers or blows out
                if zt >= -self.exit_z or (use_stop and zt <= -self.stop_z):
                    cur = 0.0
            else:  # cur == -1.0; short the spread
                if zt <= self.exit_z or (use_stop and zt >= self.stop_z):
                    cur = 0.0
            state[t] = cur

        st = pd.Series(state, index=spread.index)
        prev = st.shift(1, fill_value=0.0)
        long_entries = ((st == 1.0) & (prev != 1.0)).astype(bool)
        long_exits = ((prev == 1.0) & (st != 1.0)).astype(bool)
        short_entries = ((st == -1.0) & (prev != -1.0)).astype(bool)
        short_exits = ((prev == -1.0) & (st != -1.0)).astype(bool)

        return Signal(
            long_entries=long_entries.reset_index(drop=True),
            long_exits=long_exits.reset_index(drop=True),
            short_entries=short_entries.reset_index(drop=True),
            short_exits=short_exits.reset_index(drop=True),
        )
