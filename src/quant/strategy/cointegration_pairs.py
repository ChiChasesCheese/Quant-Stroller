"""Engle-Granger pairs trading on a rolling cointegration window.

Economic thesis
---------------
If two log-price series ``y_t`` and ``x_t`` are cointegrated then there
exist scalars ``a, b`` such that the residual ``r_t = y_t - b*x_t - a`` is
mean-reverting even when ``y`` and ``x`` are each individually a random
walk. The trade is direct: bet on ``r_t`` reverting whenever it strays far
from its own mean.

This is the textbook Engle-Granger two-step (Engle & Granger, *Econometrica*
1987). On FX it is one of the cleanest cointegration setups available
because (a) major-currency log-rates share genuine macroeconomic drivers
(rate-differential, real-yield, terms-of-trade), and (b) on the multi-year
horizon, central-bank reaction functions keep closely-linked pairs
(AUD-NZD, EUR-GBP, NOK-SEK) anchored.

What this is *not*
------------------
- Not a static hedge ratio. We re-estimate ``b`` on a rolling window
  (default 252 trading days). A static ``b`` fit on early sample data and
  held forever drifts out of cointegration by mid-sample and produces
  look-alike "alpha" that is just uncaptured trend in leg-vs-leg drift.
- Not a unit-root test in production. A formal ADF / Phillips-Perron screen
  belongs in pair *selection* (offline), not inside the live signal --
  running it every bar is expensive and adds no decision value once the
  pair is already chosen on prior evidence.
- Not a hedge ratio that uses today's data. Like every rolling stat in
  ``trend_following.py`` and ``bb_reversion.py``, the OLS coefficients are
  ``shift(1)``-ed: ``b`` acting on bar ``t`` was fit through bar ``t-1``.

Signal construction
-------------------
Inputs (causal, all rolling):

  - ``y_t``         = log(close_leg1) at bar t
  - ``x_t``         = log(close_leg2) at bar t
  - ``b_t, a_t``    = OLS slope/intercept on the window ``[t-H+1, t]`` then
                      shifted by 1 to become the live coefficients at t+1
  - ``spread_t``    = y_t - b_t*x_t - a_t          (uses shifted b/a)
  - ``z_t``         = (spread_t - mean_z) / std_z  (rolling window length Z)

State (-1, 0, +1) is driven by *events*:

  long_entry  : z_t < -entry_z          -> buy spread (long leg1, short b*leg2)
  short_entry : z_t > +entry_z          -> sell spread (short leg1, long b*leg2)
  long_exit   : state was +1 AND (z_t >= -exit_z OR |z_t| > stop_z
                                                 OR held_bars > max_hold)
  short_exit  : state was -1 AND (z_t <=  exit_z OR |z_t| > stop_z
                                                 OR held_bars > max_hold)

A True in ``Signal.long_entries`` corresponds to taking the long-spread leg
(buying leg1, selling b*leg2). Engines that only consume long entries
(today's ``VBTEngine``) will see only that side, which collapses the
strategy to a leg1-only mean-reverter -- useful as a smoke test but missing
half the alpha. The market-neutral backtest in
``research/cointegration_pairs_backtest.py`` consumes both sides of the
``Signal`` and trades both legs.

Why a hard z-stop
-----------------
Mean-reversion's failure mode is precisely "the relationship broke and the
spread keeps widening". A hard z-stop at +/-4 sigma liquidates before the
drawdown becomes unbounded. Combined with the time stop, the joint
tail-loss is bounded by ``max(stop_z * sigma, max_hold-bar drift)``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


def rolling_ols(y: pd.Series, x: pd.Series, window: int) -> tuple[pd.Series, pd.Series]:
    """Rolling univariate OLS ``y = alpha + beta*x``. Returns (beta, alpha).

    Uses the cov/var identity rather than numpy.linalg per window -- about
    50x faster on the windows we care about (200-500 bars) and numerically
    stable for non-degenerate float64 series. Returns NaN on the leading
    ``window-1`` bars and wherever ``var(x)`` over the window is zero.
    """
    if window < 2:
        raise ValueError(f"window must be >= 2, got {window}")
    mean_x = x.rolling(window).mean()
    mean_y = y.rolling(window).mean()
    mean_xy = (x * y).rolling(window).mean()
    mean_xx = (x * x).rolling(window).mean()
    cov_xy = mean_xy - mean_x * mean_y
    var_x = mean_xx - mean_x * mean_x
    # Avoid division by zero quietly -- NaN propagates the "no signal" semantics.
    beta = cov_xy / var_x.where(var_x > 0)
    alpha = mean_y - beta * mean_x
    return beta, alpha


class EngleGrangerPairs(Strategy):
    """Long-or-short pairs trading on a rolling cointegration residual.

    Input ``bars`` must have the standard ``[ts, open, high, low, close, volume]``
    columns *and* a ``close_y`` column with the second-leg close. The
    primary leg is taken as ``close`` (=y in the OLS); the hedge leg is
    ``close_y`` (=x). The ordering matters only for sign of b; it does not
    change the trade direction (long-spread is always "leg1 cheap vs leg2").
    """

    name = "eg_pairs"

    def __init__(
        self,
        hedge_window: int = 252,
        z_window: int = 60,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        stop_z: float = 4.0,
        max_hold: int = 30,
    ) -> None:
        """
        Args:
            hedge_window: rolling OLS window for the cointegration b.
                One trading year (252) is the default -- long enough to
                average out short-term noise, short enough to chase slow
                regime drift.
            z_window: rolling window for spread mean / stdev. Should be
                <= hedge_window; 60 (~ 3 trading months) is a Connors-style
                short horizon -- long enough to be stable, short enough that
                a stale residual mean doesn't drag entry decisions.
            entry_z: |z| threshold to open a position. 2.0 ~ 95th percentile
                of a standard normal -- frequent enough to harvest, rare
                enough that fees don't dominate.
            exit_z: |z| threshold to close a position. Exit before z fully
                reverts to 0 to avoid the tail where the spread overshoots.
                Must be < entry_z; otherwise positions never close.
            stop_z: |z| threshold for forced liquidation (cointegration
                broken). 4.0 means we eat a 2sigma adverse move before bailing.
            max_hold: maximum bars per trade. Mean reversion that takes more
                than ~6 weeks (default 30 trading days) usually isn't going
                to revert.
        """
        if hedge_window < 5:
            raise ValueError(f"hedge_window must be >= 5, got {hedge_window}")
        if z_window < 2:
            raise ValueError(f"z_window must be >= 2, got {z_window}")
        if entry_z <= 0 or exit_z < 0 or stop_z <= 0:
            raise ValueError("z thresholds must be positive (exit_z may be 0)")
        if exit_z >= entry_z:
            raise ValueError(
                f"exit_z ({exit_z}) must be < entry_z ({entry_z}) -- "
                "otherwise entries immediately re-trigger an exit."
            )
        if stop_z <= entry_z:
            raise ValueError(
                f"stop_z ({stop_z}) must be > entry_z ({entry_z}) -- "
                "otherwise the stop fires before the entry."
            )
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")
        self.hedge_window = int(hedge_window)
        self.z_window = int(z_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.stop_z = float(stop_z)
        self.max_hold = int(max_hold)
        self.name = (
            f"eg_pairs_h{hedge_window}_z{z_window}_e{entry_z:g}_x{exit_z:g}_s{stop_z:g}_h{max_hold}"
        )

    # ----- public analysis helpers (used by the backtest script too) -----

    def compute_spread(self, bars: pd.DataFrame) -> pd.DataFrame:
        """Return per-bar b, a, spread, z, all causal.

        Output columns: ``beta, alpha, spread, z``. Used by both ``signals()``
        and ``research/cointegration_pairs_backtest.py`` so the harness sees
        the exact same numbers the live strategy would see.
        """
        if "close_y" not in bars.columns:
            raise KeyError(
                "EngleGrangerPairs requires a 'close_y' column with the second-leg close price."
            )
        y = np.log(bars["close"].astype(float).replace(0, np.nan))
        x = np.log(bars["close_y"].astype(float).replace(0, np.nan))
        y = y.reset_index(drop=True)
        x = x.reset_index(drop=True)

        # Rolling b/a fit on data through bar t, then shifted: at bar t we
        # *use* the b fit on [t-H, t-1]. This is the only way to make the
        # spread strictly causal.
        beta_raw, alpha_raw = rolling_ols(y, x, self.hedge_window)
        beta = beta_raw.shift(1)
        alpha = alpha_raw.shift(1)

        spread = y - beta * x - alpha
        z_mean = spread.rolling(self.z_window).mean().shift(1)
        z_std = spread.rolling(self.z_window).std(ddof=0).shift(1)
        z = (spread - z_mean) / z_std.where(z_std > 0)

        return pd.DataFrame({"beta": beta, "alpha": alpha, "spread": spread, "z": z})

    def signals(self, bars: pd.DataFrame) -> Signal:
        df = self.compute_spread(bars)
        z = df["z"].fillna(0.0)
        n = len(z)

        # ---- raw event flags (before state machine / time-stop) ----
        long_enter = z < -self.entry_z
        short_enter = z > self.entry_z
        long_exit_ind = (z >= -self.exit_z) | (z.abs() > self.stop_z)
        short_exit_ind = (z <= self.exit_z) | (z.abs() > self.stop_z)

        # ---- state machine with max-hold time-stop ----
        # State semantics: +1 long-spread, -1 short-spread, 0 flat.
        # We can't fully vectorize because the time-stop is path-dependent.
        z_arr = z.to_numpy()
        state = np.zeros(n, dtype=np.int8)
        held = 0
        cur = 0
        for t in range(n):
            zt = z_arr[t]
            if not np.isfinite(zt):
                # Treat NaN as "stay flat": nothing fires until both b and
                # the z-window are warm.
                state[t] = 0
                cur = 0
                held = 0
                continue
            if cur == 0:
                # New entries only inside the (entry_z, stop_z] band. If |z|
                # is already past stop_z the relationship is presumed broken
                # -- we don't fade a regime shift on its first day.
                if -self.stop_z <= zt < -self.entry_z:
                    cur = 1
                    held = 1
                elif self.entry_z < zt <= self.stop_z:
                    cur = -1
                    held = 1
                # else stay flat
            elif cur == 1:
                held += 1
                # Long-spread exit triggers
                if (
                    zt >= -self.exit_z
                    or abs(zt) > self.stop_z
                    or (self.max_hold > 0 and held > self.max_hold)
                ):
                    cur = 0
                    held = 0
            else:  # cur == -1
                held += 1
                if (
                    zt <= self.exit_z
                    or abs(zt) > self.stop_z
                    or (self.max_hold > 0 and held > self.max_hold)
                ):
                    cur = 0
                    held = 0
            state[t] = cur

        state_s = pd.Series(state, index=z.index, dtype=np.int8)
        prev = state_s.shift(1, fill_value=0)

        long_entries = (state_s == 1) & (prev != 1)
        long_exits = (state_s != 1) & (prev == 1)
        short_entries = (state_s == -1) & (prev != -1)
        short_exits = (state_s != -1) & (prev == -1)

        # Sanity: silence the unused-name warnings (raw event flags exist for
        # future engines that want to consume them; today's state machine
        # already encodes the same logic).
        del long_enter, short_enter, long_exit_ind, short_exit_ind

        return Signal(
            long_entries=long_entries.astype(bool).reset_index(drop=True),
            long_exits=long_exits.astype(bool).reset_index(drop=True),
            short_entries=short_entries.astype(bool).reset_index(drop=True),
            short_exits=short_exits.astype(bool).reset_index(drop=True),
        )
