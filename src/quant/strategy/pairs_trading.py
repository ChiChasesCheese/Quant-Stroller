"""Cointegration pairs trading (market-neutral statistical arbitrage).

Economic thesis
---------------
Two assets whose prices are driven by a shared economic factor tend to move
together. When their *relationship* — not their level — temporarily dislocates,
the dislocation reverts. This is the oldest and most robust stat-arb idea
(Gatev-Goetzmann-Rouwenhorst 2006, "Pairs Trading: Performance of a
Relative-Value Arbitrage Rule"; Engle-Granger 1987 for the cointegration
formalism; Vidyamurthy 2004 for the trading mechanics).

Unlike every other strategy already in this repo — SMA crossover, Donchian
trend-following, cross-sectional / dual / tilted momentum, risk parity,
Bollinger reversion — which are all *directional and long-biased*, pairs
trading is **market-neutral**: it is simultaneously long one leg and short the
other, so it carries almost no exposure to the common factor (the broad market,
or — for FX — the US dollar). Its return stream is therefore close to
uncorrelated with the existing book, which is precisely where its portfolio
value lies. It also earns its keep when directional strategies struggle: a
choppy, range-bound, risk-off regime (e.g. 2022) is when relationships hold and
trends whipsaw.

The spread and its z-score
--------------------------
Given two price series ``A`` and ``B`` we form a cointegrating spread

    spread_t = log(A_t) - beta_t * log(B_t)

where ``beta_t`` is a strictly causal *rolling* hedge ratio (rolling OLS slope
of ``log A`` on ``log B`` over the trailing ``beta_window`` bars). Using a
rolling rather than a single full-sample beta keeps the hedge adapted to a
slowly drifting relationship and — critically — avoids fitting the hedge ratio
on data the trade has not yet seen.

If the pair is cointegrated the spread is (locally) stationary, so we trade its
z-score

    z_t = (spread_t - mean_w(spread)_t) / std_w(spread)_t

against symmetric thresholds:

  - ``z <= -entry_z``  → spread is *cheap*  → **go long the spread**
                         (long A, short ``beta`` units of B).
  - ``z >= +entry_z``  → spread is *rich*   → **go short the spread**
                         (short A, long ``beta`` units of B).
  - ``|z| <= exit_z``  → relationship has re-converged → flatten.
  - ``|z| >= stop_z``  → divergence is no longer mean-reverting (structural
                         break / broken cointegration) → stop out.
  - held > ``max_hold`` bars → time-stop, flatten regardless.

The ``stop_z`` and ``max_hold`` guards are what separate a survivable pairs
book from the classic blow-up: a pair that *de*-cointegrates (one leg
re-rates permanently) will otherwise bleed forever as the "reversion" never
arrives. Getting out on a large, persistent divergence caps that tail.

ABC fit
-------
``Strategy.signals(bars)`` consumes a single bars frame, so the spread is
treated as a synthetic instrument: ``bars["close"]`` is the spread series and
the four-field ``Signal`` maps perfectly onto it — ``long_*`` for the
long-spread leg, ``short_*`` for the short-spread leg. Build the spread frame
with :func:`build_spread` from the two raw legs first. The signed position
(-1 short / 0 flat / +1 long the spread) is also exposed via
:meth:`PairsTrading.position` so a backtester can compute the realised
two-leg P&L directly rather than treating the spread as a tradeable price
(a spread crosses zero, so it is *not* a valid price for a long-only engine).

Causality
---------
Every quantity — the rolling hedge ratio, the rolling z-score moments, and the
position state machine — uses only bars at or before ``t``. The state at ``t``
is acted on at ``t+1`` by the engine (or by the caller's one-bar position
shift). Truncating the input never changes the signals on the retained prefix;
this is asserted in the test-suite.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


def rolling_hedge_ratio(y: pd.Series, x: pd.Series, window: int) -> pd.Series:
    """Strictly causal rolling OLS slope of ``y`` on ``x``.

    ``beta_t = Cov_window(x, y)_t / Var_window(x)_t`` over the trailing
    ``window`` observations ending at (and including) ``t``. No intercept is
    needed because the spread's z-score is de-meaned downstream. Bars where the
    window is incomplete or ``x`` has zero variance yield ``NaN``.

    Args:
        y: dependent series (e.g. ``log(A)``).
        x: regressor series (e.g. ``log(B)``).
        window: trailing window length; must be >= 2.

    Returns:
        Series of rolling slopes aligned on the inputs' index.
    """
    if window < 2:
        raise ValueError(f"window must be >= 2, got {window}")
    cov = y.rolling(window).cov(x)
    var = x.rolling(window).var()
    beta = cov / var.where(var > 0)
    return beta.rename("beta")


def build_spread(
    close_a: pd.Series,
    close_b: pd.Series,
    beta_window: int = 60,
    use_log: bool = True,
) -> pd.DataFrame:
    """Construct a synthetic spread bars frame from two price legs.

    ``spread_t = f(A_t) - beta_t * f(B_t)`` where ``f`` is ``log`` (default) or
    identity, and ``beta_t`` is the causal rolling hedge ratio. The result is a
    standard bars frame (``ts/open/high/low/close/volume``) with the spread in
    every price column, suitable to feed straight into
    :meth:`PairsTrading.signals`. A ``beta`` column is appended so a backtester
    can reconstruct the two-leg weights.

    Args:
        close_a: first leg close prices, indexed by timestamp.
        close_b: second leg close prices, aligned to ``close_a``.
        beta_window: trailing window for the rolling hedge ratio.
        use_log: take logs before differencing (recommended — keeps the hedge
            ratio scale-free and the spread additive in returns).

    Returns:
        Bars DataFrame with columns ``[ts, open, high, low, close, volume, beta]``.
    """
    a, b = close_a.align(close_b, join="inner")
    a = a.astype(float)
    b = b.astype(float)
    if use_log:
        if (a <= 0).any() or (b <= 0).any():
            raise ValueError("use_log=True requires strictly positive prices")
        fa, fb = np.log(a), np.log(b)
    else:
        fa, fb = a, b
    beta = rolling_hedge_ratio(fa, fb, beta_window)
    spread = (fa - beta * fb).rename("spread")
    ts = pd.Series(a.index, index=a.index, name="ts")
    return pd.DataFrame(
        {
            "ts": ts.to_numpy(),
            "open": spread.to_numpy(),
            "high": spread.to_numpy(),
            "low": spread.to_numpy(),
            "close": spread.to_numpy(),
            "volume": np.zeros(len(spread)),
            "beta": beta.to_numpy(),
        }
    ).reset_index(drop=True)


class PairsTrading(Strategy):
    """Symmetric z-score reversion on a cointegration spread (long & short)."""

    def __init__(
        self,
        z_window: int = 60,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        stop_z: float = 4.0,
        max_hold: int = 0,
    ) -> None:
        """
        Args:
            z_window: rolling window for the spread's mean and stdev (the
                z-score normaliser). Must be >= 2.
            entry_z: open a position when ``|z|`` first exceeds this. Must be
                > ``exit_z``.
            exit_z: flatten when ``|z|`` falls back to this band. Must be >= 0.
            stop_z: hard stop — flatten when ``|z|`` exceeds this (broken
                cointegration). Must be > ``entry_z``, or 0 to disable.
            max_hold: maximum bars held before a forced time-stop exit. 0
                disables the time-stop.
        """
        if z_window < 2:
            raise ValueError(f"z_window must be >= 2, got {z_window}")
        if exit_z < 0:
            raise ValueError(f"exit_z must be >= 0, got {exit_z}")
        if entry_z <= exit_z:
            raise ValueError(f"entry_z ({entry_z}) must be > exit_z ({exit_z})")
        if stop_z != 0 and stop_z <= entry_z:
            raise ValueError(f"stop_z ({stop_z}) must be > entry_z ({entry_z}) or 0 to disable")
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")
        self.z_window = int(z_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.stop_z = float(stop_z)
        self.max_hold = int(max_hold)
        self.name = f"pairs_z{z_window}_e{entry_z:g}_x{exit_z:g}_s{stop_z:g}_h{max_hold}"

    def zscore(self, bars: pd.DataFrame) -> pd.Series:
        """Causal rolling z-score of the spread (``bars['close']``)."""
        spread = bars["close"].astype(float).reset_index(drop=True)
        mean = spread.rolling(self.z_window).mean()
        std = spread.rolling(self.z_window).std(ddof=0)
        z = (spread - mean) / std.where(std > 0)
        return z.rename("zscore")

    def position(self, bars: pd.DataFrame) -> pd.Series:
        """Signed target state per bar: +1 long spread, -1 short, 0 flat.

        Path-dependent (entry/exit/stop/time-stop), so computed with a single
        causal left-to-right scan. The caller must shift this by one bar before
        applying returns — the state at ``t`` is tradeable only at ``t+1``.
        """
        z = self.zscore(bars).to_numpy()
        n = len(z)
        state = np.zeros(n, dtype=float)
        cur = 0.0
        held = 0
        for t in range(n):
            zt = z[t]
            if np.isnan(zt):
                cur, held = 0.0, 0
                state[t] = 0.0
                continue
            if cur == 0.0:
                if zt <= -self.entry_z:
                    cur, held = 1.0, 1
                elif zt >= self.entry_z:
                    cur, held = -1.0, 1
            else:
                held += 1
                reverted = abs(zt) <= self.exit_z
                stopped = self.stop_z != 0 and abs(zt) >= self.stop_z
                timed = self.max_hold > 0 and held > self.max_hold
                if reverted or stopped or timed:
                    cur, held = 0.0, 0
            state[t] = cur
        return pd.Series(state, name="position")

    def signals(self, bars: pd.DataFrame) -> Signal:
        state = self.position(bars)
        prev = state.shift(1, fill_value=0.0)
        long_entries = (state > 0.5) & (prev <= 0.5)
        long_exits = (state <= 0.5) & (prev > 0.5)
        short_entries = (state < -0.5) & (prev >= -0.5)
        short_exits = (state >= -0.5) & (prev < -0.5)
        return Signal(
            long_entries=long_entries.astype(bool).reset_index(drop=True),
            long_exits=long_exits.astype(bool).reset_index(drop=True),
            short_entries=short_entries.astype(bool).reset_index(drop=True),
            short_exits=short_exits.astype(bool).reset_index(drop=True),
        )
