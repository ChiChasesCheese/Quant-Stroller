"""Cointegration-based pairs trading (statistical arbitrage on two assets).

Economic thesis
---------------
Two assets that are economically linked tend to share a stochastic trend.
Their *spread* — the residual of one regressed on the other — should be
stationary, oscillating around a stable mean even when each leg drifts.
Whenever the spread diverges far from its rolling mean, it is statistically
likely to revert; trading that reversion captures the spread's mean
reversion premium without taking a directional view on either leg.

References:

  - Gatev, Goetzmann, Rouwenhorst (2006), "Pairs Trading: Performance of
    a Relative-Value Arbitrage Rule" — the canonical empirical study of
    distance-based pairs on US stocks 1962-2002. Documents ~11 % ann.
    excess return from a simple 2-sigma divergence rule.
  - Engle & Granger (1987), "Co-Integration and Error Correction" —
    statistical foundation: if two non-stationary series have a stationary
    linear combination, their joint dynamics can be decomposed into a
    common stochastic trend plus a transient error term that mean-reverts.
  - Vidyamurthy (2004), "Pairs Trading: Quantitative Methods and Analysis"
    — practitioner's guide; introduces the rolling-beta / z-threshold
    machinery used here.

Why this is a complement, not a substitute, to anything in the repo
-------------------------------------------------------------------
Every existing strategy is *single-leg directional* — long an asset (or
basket) when a trend/rank signal fires. The repo's procyclical sleeve
(sma_crossover, dual_momentum, trend_following, cs_momentum,
momentum_tilted_rp, topk_momentum_rp, regime, risk_parity, universal_rp,
grid) takes directional asset exposure; the counter-trend sleeve
(bb_reversion) takes directional asset exposure too. None of them
express a *relative-value* view.

Pairs trading produces equity that is, by construction, neutral to the
common factor driving both legs. Its return stream therefore has a
structurally near-zero beta to both single-asset trend signals and to
buy-and-hold, regardless of regime. That is the diversification slot it
fills.

Signal construction
-------------------

Let A be the primary leg (the ``close`` column of the input bars frame)
and B be the hedge leg (passed in via the constructor as a pd.Series
indexed identically to ``bars.ts``). All math is in log-prices so the
spread is dimensionless and the hedge ratio has a natural "elasticity"
interpretation.

  1. Rolling hedge ratio β_t (causal): for each t,
         β_t = Cov(log A, log B; window = beta_window, ending at t-1)
                / Var(log B;     window = beta_window, ending at t-1)
     The shift(1) is mandatory — using window-ending-at-t would let the
     current bar's joint move help fit the regression for the current
     decision. (Same shift discipline as ``trend_following.py`` and
     ``bb_reversion.py``.)

  2. Spread (log-residual):
         s_t = log A_t  -  β_t · log B_t

  3. Rolling z-score (causal):
         z_t = (s_t - mean_t-1(s)) / std_t-1(s)
     where mean and std are over a rolling ``z_window`` ending at t-1.
     Again shifted so the current bar's spread does not bias its own
     scaling.

Entry / exit logic
------------------

Entry (only when currently flat):
    long-spread:   z_t ≤ -entry_z        (spread too low,  buy A / sell B)
    short-spread:  z_t ≥ +entry_z        (spread too high, sell A / buy B)

Exit (when currently in a position):
    long-spread:   z_t ≥ -exit_z  (mean-reversion close)
                   OR z_t ≥ +stop_z  (blow-out stop loss, spread diverged
                                       further past entry — kill it)
                   OR held_for_max_hold bars (time stop)
    short-spread:  mirror of the above

The ``exit_z`` default (0.5) is *closer to the mean than ``entry_z``* but
not exactly 0 — letting trades close at z = 0 means we wait for full
reversion and watch many half-converged spreads bleed back out. Closing
at half-sigma captures most of the convergence with less holding-time
exposure. Gatev/Goetzmann/Rouwenhorst's original rule closes at z = 0;
this is a sensible practitioner adjustment that has been documented to
improve Sharpe at the cost of total return (Krauss, "Statistical
Arbitrage Pairs Trading Strategies", JEPS 2017).

The ``stop_z`` default (4.0) is the GGR-style blow-out guard. A spread
that has moved from +2 to +4 standard deviations is no longer obeying
the rolling distribution it was estimated under — the cointegration is
either broken or shifting at this point, and a wider z is more likely a regime change
than a mean-reversion opportunity. Closing here is honest about the
limits of the model.

The Signal returned describes the **spread** position, not the primary
leg in isolation. Treat the ``long_entries`` series as "go long the
spread (long A, short B)" and ``short_entries`` as "go short the spread
(short A, long B)". A standard single-asset engine (vbt_engine,
bt_engine) will only execute leg A and will therefore *systematically
mis-attribute the P&L*. For honest backtesting use the two-leg executor
in ``research/pairs_trading_backtest.py`` which computes the realized
P&L as ``position_t · (return_A_t - β_t · return_B_t)`` net of fees on
both legs.

What is intentionally *not* here
--------------------------------
- A stationarity test (Engle-Granger ADF) to *select* pairs. Selection
  is a one-time decision; here we trust the *user* to supply a known
  cointegrated pair (e.g., AUD/USD vs NZD/USD: both commodity-currency
  USD-denominated quotes). Wrapping selection into a strategy class
  blurs research and execution. A standalone selection utility can be
  added later under ``quant.alpha``.
- Dynamic hedge ratios via Kalman filter. The rolling-OLS β implemented
  here is an unbiased, causally-correct estimator that copes with slow
  drift; a Kalman recursion is the standard upgrade but adds two
  parameters (process and measurement variance) that require tuning.
  Defer until rolling-OLS proves insufficient.
- Volatility-scaled position sizing. The Strategy ABC is binary
  long/flat/short. Vol scaling lives at the portfolio level.
- Multiple simultaneous pairs. The Strategy is per-pair; aggregation of
  multiple pairs is a portfolio concern.

Parameter recipes by asset class
--------------------------------

The right window depends on the residual half-life of the spread:

================  ====================  ============  ============
Asset class       Typical half-life     z_window      max_hold
================  ====================  ============  ============
Equity stat-arb   3-20 trading days     20-60 bars    20-60 bars
ETF sector pairs  10-40 days            60 bars       60 bars
G10 FX cross      6-12 months           **252** bars  126 bars
================  ====================  ============  ============

The constructor defaults (z_window=60, max_hold=60) are a reasonable
middle ground for equity stat-arb. For FX use, override to z_window=252
and max_hold=126 — these are the parameters Gatev/Goetzmann/Rouwenhorst
2006 used for their 12-month formation / 6-month trading rule. The
mismatch between window and half-life is the single biggest cause of
pair strategies bleeding out: a 20-bar window on a 250-bar-half-life
spread sees noise as divergence and exits long before reversion.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class PairsTrading(Strategy):
    """Z-score-threshold pairs trading on a rolling cointegration spread.

    Args:
        hedge_close: close price series for the hedge leg (asset B). Must
            be indexed identically (positionally) to the ``bars`` frame
            passed to :meth:`signals`. Caller is responsible for the
            alignment. Strictly positive values required (log is taken).
        beta_window: rolling window for the OLS hedge ratio. 60 bars
            (~3 months daily) is a practitioner default. **Important**:
            for slowly-mean-reverting pairs (FX, large-cap ETFs) the
            spread half-life is months — use a longer beta_window
            (252 bars) and a matched z_window. See the recipes in the
            module docstring.
        z_window: rolling window for the spread z-score. 60 bars is the
            default middle-ground; **for FX use z_window=252** (matches
            GGR 2006 12-month formation period and FX cointegration's
            typical multi-month half-life). For fast-reverting equity
            pairs the Avellaneda-Lee 60-day choice is appropriate.
        entry_z: |z| threshold to open a position. 2.0 is GGR's original.
        exit_z: |z| threshold to close on mean reversion. 0.5 — see
            module docstring rationale.
        stop_z: |z| blow-out stop. 4.0 — see module docstring rationale.
            Set 0 to disable.
        max_hold: maximum bars a position may be held. 20 (~1 month) is
            the GGR holding-period cap. ``0`` disables.

    Raises:
        ValueError: any threshold or window violates basic ordering
            constraints (windows ≥ 2, 0 < exit_z < entry_z, stop_z above
            entry_z when enabled).
    """

    def __init__(
        self,
        hedge_close: pd.Series,
        beta_window: int = 60,
        z_window: int = 60,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        stop_z: float = 4.0,
        max_hold: int = 60,
    ) -> None:
        if beta_window < 2:
            raise ValueError(f"beta_window must be >= 2, got {beta_window}")
        if z_window < 2:
            raise ValueError(f"z_window must be >= 2, got {z_window}")
        if entry_z <= 0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0:
            raise ValueError(f"exit_z must be >= 0, got {exit_z}")
        if exit_z >= entry_z:
            raise ValueError(f"exit_z ({exit_z}) must be < entry_z ({entry_z})")
        if stop_z != 0 and stop_z <= entry_z:
            raise ValueError(f"stop_z ({stop_z}) must be > entry_z ({entry_z}) when enabled")
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")

        self.hedge_close = hedge_close.astype(float)
        self.beta_window = int(beta_window)
        self.z_window = int(z_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.stop_z = float(stop_z)
        self.max_hold = int(max_hold)
        self.name = (
            f"pairs_b{beta_window}_z{z_window}_in{entry_z:g}_out{exit_z:g}"
            f"_stop{stop_z:g}_h{max_hold}"
        )

    # ----- public diagnostics ------------------------------------------

    def compute_spread(self, bars: pd.DataFrame) -> pd.DataFrame:
        """Return per-bar (beta, spread, z) for diagnostics / unit tests.

        All series are causally shifted (``shift(1)`` applied to rolling
        statistics) so the returned values at bar t may be used to make
        a decision at bar t without look-ahead.

        The hedge leg is aligned positionally to ``bars`` (i.e., row i
        of ``self.hedge_close`` pairs with row i of ``bars``); any
        mismatch in length raises.
        """
        close_a = bars["close"].astype(float).reset_index(drop=True)
        n = len(close_a)
        if len(self.hedge_close) != n:
            raise ValueError(f"hedge_close length {len(self.hedge_close)} != bars length {n}")
        close_b = self.hedge_close.reset_index(drop=True).astype(float)

        # Log-prices. np.log of a non-positive becomes NaN/inf — keep the
        # NaN propagation rather than masking, so a bad input is loud.
        log_a = np.log(close_a)
        log_b = np.log(close_b)

        # Rolling causal OLS beta:  Cov(la, lb) / Var(lb), shifted by 1.
        # Both stats use ddof=1 (pandas default for cov) — the (n-1) factor
        # cancels in the ratio, but mixing ddof would put a spurious
        # N/(N-1) bias on the slope estimate.
        cov = log_a.rolling(self.beta_window).cov(log_b).shift(1)
        var = log_b.rolling(self.beta_window).var().shift(1)
        # Guard zero-variance (constant hedge series): produces NaN beta,
        # which propagates to NaN spread / z and disables signals there.
        with np.errstate(divide="ignore", invalid="ignore"):
            beta = cov / var.replace(0, np.nan)

        spread = log_a - beta * log_b

        # Rolling causal z-score of the spread.
        sp_mean = spread.rolling(self.z_window).mean().shift(1)
        sp_std = spread.rolling(self.z_window).std(ddof=0).shift(1)
        # Numeric guard. When the rolling spread is essentially constant
        # (degenerate / perfectly cointegrated input), std is dominated by
        # FP noise (~1e-17). Dividing through gives nonsense z that can
        # cross any threshold. Treat sub-epsilon std as undefined.
        sp_std = sp_std.where(sp_std > 1e-10)
        with np.errstate(divide="ignore", invalid="ignore"):
            z = (spread - sp_mean) / sp_std

        return pd.DataFrame(
            {
                "beta": beta.reset_index(drop=True),
                "spread": spread.reset_index(drop=True),
                "z": z.reset_index(drop=True),
            }
        )

    # ----- core API ----------------------------------------------------

    def signals(self, bars: pd.DataFrame) -> Signal:
        n = len(bars)
        if n == 0:
            empty = pd.Series([], dtype=bool)
            return Signal(
                long_entries=empty,
                long_exits=empty,
                short_entries=empty.copy(),
                short_exits=empty.copy(),
            )

        diag = self.compute_spread(bars)
        z = diag["z"].to_numpy()

        # State machine: per bar emit one of {flat, long-spread, short-spread}.
        # The path-dependence is two-fold: (a) max_hold counter resets on flip
        # or flat, (b) blow-out stop is asymmetric (exit at +stop_z when long,
        # at -stop_z when short). One O(n) pass is unavoidable.
        state = np.zeros(n, dtype=np.int8)  # 0 = flat, +1 = long, -1 = short
        held_bars = 0
        cur = 0
        for t in range(n):
            zt = z[t]
            if not np.isfinite(zt):
                state[t] = cur
                if cur != 0:
                    held_bars += 1
                continue

            if cur == 0:
                # Flat: check entry conditions.
                if zt <= -self.entry_z:
                    cur = 1
                    held_bars = 1
                elif zt >= self.entry_z:
                    cur = -1
                    held_bars = 1
            elif cur == 1:
                # Long spread.
                hit_mean = zt >= -self.exit_z
                hit_stop = self.stop_z > 0 and zt >= self.stop_z
                hit_time = self.max_hold > 0 and held_bars >= self.max_hold
                if hit_mean or hit_stop or hit_time:
                    cur = 0
                    held_bars = 0
                else:
                    held_bars += 1
            else:  # cur == -1
                # Short spread.
                hit_mean = zt <= self.exit_z
                hit_stop = self.stop_z > 0 and zt <= -self.stop_z
                hit_time = self.max_hold > 0 and held_bars >= self.max_hold
                if hit_mean or hit_stop or hit_time:
                    cur = 0
                    held_bars = 0
                else:
                    held_bars += 1
            state[t] = cur

        # Convert state → entry / exit booleans (transitions only).
        prev = np.concatenate(([0], state[:-1]))
        long_entries = (state == 1) & (prev != 1)
        long_exits = (prev == 1) & (state != 1)
        short_entries = (state == -1) & (prev != -1)
        short_exits = (prev == -1) & (state != -1)

        return Signal(
            long_entries=pd.Series(long_entries),
            long_exits=pd.Series(long_exits),
            short_entries=pd.Series(short_entries),
            short_exits=pd.Series(short_exits),
        )
