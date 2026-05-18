"""Cointegration-pair z-score mean reversion (Engle-Granger / OU-style).

Economic thesis
---------------
Two assets driven by a shared latent factor (commodity-currency twins like
AUD/USD ~ NZD/USD; SNB-managed CHF vs EUR; sector-pair within an industry)
co-move on the slow latent factor but diverge transiently on idiosyncratic
flow. If the divergence is stationary (cointegrated), the spread
``S = Y - β·X`` is a mean-reverting Ornstein-Uhlenbeck process and the
expected return from trading the reversion is positive *gross* — net of
costs it survives in pairs that have economically grounded co-integration
rather than spurious in-sample correlation.

The canonical references:

  - Engle & Granger (1987), "Co-integration and Error Correction" — the
    statistical foundation for testing whether two non-stationary series
    have a stationary linear combination.
  - Gatev, Goetzmann & Rouwenhorst (2006), "Pairs Trading: Performance of
    a Relative-Value Arbitrage Rule" — establishes the long-horizon
    profitability of the simple distance-based pair selection and
    z-score trade rule on US equity pairs (1962-2002, ~11 % annualized
    excess return before transaction costs).
  - Avellaneda & Lee (2010), "Statistical Arbitrage in the U.S. Equities
    Market" — formalizes the OU-process modelling of the residual after
    factor extraction, with a clean entry/exit rule on the z-score.

Why this is a complement, not a substitute, to existing strategies
------------------------------------------------------------------
Every strategy currently in the repository operates on a *single* price
series at a time (or a basket where each weight is independently
constructed from each asset's own history). None of them encode a
*relationship* between two specific assets — i.e. none of them produce a
trade because asset A diverged from asset B. The repo's only
mean-reversion strategy, ``bb_reversion``, reverts each asset to its own
moving average; this strategy reverts a pair's relative price to the
pair's joint moving average. The mechanical sources of P&L are different,
so the equity-curve correlation should be structurally close to zero.

Long *and* short
----------------
Pairs trading is intrinsically bidirectional: low z-score → spread is
under-priced → long the spread (long Y, short β·X). High z-score → long
β·X, short Y. The single-asset ``Strategy`` ABC exposes this through
``Signal.short_entries / short_exits``, which until now no shipped
strategy uses. The bidirectional ``Signal`` is the surface this module
relies on; the dollar-neutralization (the X-leg sizing using β) lives in
the pair-aware backtest harness in ``research/pairs_zreversion_backtest.py``
because the engine's job is execution, not pair semantics.

Signal construction
-------------------
Inputs to the strategy are the *spread* ``S_t`` already constructed by
the pair-aware caller (so this class doesn't care whether the pair is
two FX rates, two equities, or an equity-vs-commodity cross). Then,
with rolling window w and entry/exit thresholds e_z / x_z:

    mu_t  = SMA_w(S)_t                            (shifted by 1 bar)
    sd_t  = std_w(S)_t                            (shifted by 1 bar)
    z_t   = (S_t - mu_t) / sd_t

    long_entry_t  = z_t < -e_z
    long_exit_t   = z_t > -x_z   OR   held_for_max_hold
    short_entry_t = z_t > +e_z
    short_exit_t  = z_t < +x_z   OR   held_for_max_hold

Both rolling stats are ``shift(1)``-ed — same causality discipline as the
rest of the repo. The asymmetric exit (closer to 0 than the entry) is
deliberate: it captures the *mean*-reversion expected value while still
leaving room for the spread to overshoot in the same direction without
flipping a position.

State machine
-------------
A long-only state machine would suffice for one side; we need two states
(``long_spread``, ``short_spread``, ``flat``) and we explicitly forbid
flipping straight from long to short in one bar — that requires a hard
``flat`` transition first, otherwise a single z-flip would whipsaw the
position at twice the fee. The flip-prevention is a documented stat-arb
practice (Avellaneda-Lee §4) and matches what brokers actually do
sequentially anyway.

Conflict resolution
-------------------
If multiple events fire on the same bar (extremely rare; mathematically
impossible for z_t to satisfy z_t < -e_z and z_t > +x_z simultaneously
when ``e_z, x_z > 0``), entry events take priority. Time-stop is checked
last, so a fresh entry on a bar that would also force-exit a prior
position correctly re-enters the new direction.

What is intentionally *not* here
--------------------------------
- **Hedge ratio estimation**. The spread is an input; the caller is
  responsible for choosing β. This decouples "what is the pair" from
  "when do we trade". Helpers ``ols_hedge_ratio`` and ``rolling_spread``
  below provide a textbook OLS construction, but using log prices or a
  Kalman-filter β is a one-line swap at the caller.
- **Cointegration testing**. The strategy assumes the caller has
  validated that the spread is reasonably stationary on a training
  window. ADF / Engle-Granger gating is in the research script.
- **Volatility-scaled sizing**. Single-asset ``Strategy`` ABC is binary
  in direction; the pair-aware harness translates one unit of spread
  exposure into the appropriate dollar amounts on each leg.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


def ols_hedge_ratio(y: pd.Series, x: pd.Series) -> float:
    """OLS slope of ``y`` on ``x`` (no intercept centring done here).

    The classical Engle-Granger hedge ratio: ``beta = cov(y, x) / var(x)``.
    Both inputs must be the same length and aligned on the same index.
    NaNs are dropped pairwise. Returns 0.0 if there's no variance in x
    (degenerate input — caller's problem to detect).
    """
    df = pd.concat([y.rename("y"), x.rename("x")], axis=1).dropna()
    if df.empty:
        return 0.0
    xv = df["x"].to_numpy()
    yv = df["y"].to_numpy()
    var_x = float(np.var(xv))
    if var_x <= 0.0:
        return 0.0
    # Standard OLS slope with implicit intercept = mean-y - β·mean-x;
    # we return β only because the intercept is absorbed by the rolling
    # mean of the spread downstream.
    cov_xy = float(np.cov(xv, yv, ddof=0)[0, 1])
    return cov_xy / var_x


def rolling_spread(
    y: pd.Series,
    x: pd.Series,
    fit_window: int,
    refit_every: int,
) -> tuple[pd.Series, pd.Series]:
    """Build a causally-fit spread ``S_t = y_t - beta_t * x_t``.

    β is estimated by OLS on the prior ``fit_window`` bars and refit every
    ``refit_every`` bars; between refits β is held constant. This emulates
    a real trading desk that re-runs cointegration regressions periodically
    (e.g. monthly or quarterly) rather than every bar.

    All β values used at or before bar ``t`` are computed from data
    strictly preceding ``t``, so the resulting spread series contains no
    look-ahead bias.

    Returns
    -------
    spread : pd.Series  — same index as inputs, NaN for the warm-up period.
    beta   : pd.Series  — the β actually applied at each bar (constant
                          between refits), NaN during warm-up.
    """
    if fit_window < 20:
        raise ValueError(f"fit_window must be >= 20, got {fit_window}")
    if refit_every < 1:
        raise ValueError(f"refit_every must be >= 1, got {refit_every}")
    idx = y.index
    if not idx.equals(x.index):
        raise ValueError("y and x must share the same index")

    n = len(y)
    beta = np.full(n, np.nan)
    current_beta = np.nan
    for t in range(n):
        # Refit at the start of each refit bucket, once we've collected
        # at least ``fit_window`` strictly-prior observations.
        if t >= fit_window and (t - fit_window) % refit_every == 0:
            window_y = y.iloc[t - fit_window : t]
            window_x = x.iloc[t - fit_window : t]
            current_beta = ols_hedge_ratio(window_y, window_x)
        beta[t] = current_beta

    beta_s = pd.Series(beta, index=idx, dtype=float)
    spread = y - beta_s * x
    return spread, beta_s


class PairsZReversion(Strategy):
    """Z-score reversion on a pre-built spread series.

    Operates on the same ``bars`` DataFrame contract as other Strategies:
    ``bars["close"]`` is the spread series ``S_t`` (built upstream by
    ``rolling_spread``). The strategy doesn't need to know that ``close``
    happens to be a spread; this keeps the unit tests pair-agnostic.

    Args:
        z_window: rolling window for mean/std of the spread.
            60 = Avellaneda-Lee 2010 standard. Smaller windows over-react
            to recent noise; larger windows under-react when the
            underlying β regime is drifting.
        entry_z: |z| threshold to open a position. 2.0 is the
            Gatev-Goetzmann-Rouwenhorst classic.
        exit_z: |z| threshold to close. Must be < entry_z so we capture
            most of the reversion before exiting; 0.5 is the
            Avellaneda-Lee default. Strict 0 turns the strategy into a
            "ride to the mean", which trades less but exits later — too
            aggressive for daily bars with fees.
        max_hold: hard time-stop in bars; 0 disables. Pairs that have
            structurally broken (e.g. EUR/CHF after the 2015-Jan SNB
            de-peg) will fail to mean-revert; the time-stop bounds the
            damage. 40 days is roughly two months in equity calendar.
    """

    def __init__(
        self,
        z_window: int = 60,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        max_hold: int = 40,
    ) -> None:
        if z_window < 5:
            raise ValueError(f"z_window must be >= 5, got {z_window}")
        if entry_z <= 0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0:
            raise ValueError(f"exit_z must be >= 0, got {exit_z}")
        if exit_z >= entry_z:
            raise ValueError(f"exit_z ({exit_z}) must be strictly less than entry_z ({entry_z})")
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")
        self.z_window = int(z_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.max_hold = int(max_hold)
        self.name = f"pairs_zrev_w{z_window}_e{entry_z:g}_x{exit_z:g}_h{max_hold}"

    def _zscore(self, spread: pd.Series) -> pd.Series:
        """Rolling z-score, causally shifted. Returns NaN where the std is
        zero or the rolling window is incomplete."""
        ma = spread.rolling(self.z_window).mean().shift(1)
        sd = spread.rolling(self.z_window).std(ddof=0).shift(1)
        # Avoid divide-by-zero: if std is exactly 0 (constant spread), the
        # z-score is mathematically undefined -> NaN -> never triggers.
        sd_safe = sd.where(sd > 0)
        z = (spread - ma) / sd_safe
        return z

    def signals(self, bars: pd.DataFrame) -> Signal:
        spread = bars["close"].astype(float).reset_index(drop=True)
        n = len(spread)
        z = self._zscore(spread)

        # Event masks. Entry priority means: if today's z hits both an
        # entry and an exit threshold (impossible because exit_z < entry_z),
        # the entry wins.
        long_entry_event = (z < -self.entry_z).fillna(False).to_numpy()
        long_exit_event = (z > -self.exit_z).fillna(False).to_numpy()
        short_entry_event = (z > self.entry_z).fillna(False).to_numpy()
        short_exit_event = (z < self.exit_z).fillna(False).to_numpy()

        # State machine: -1 short / 0 flat / +1 long.
        # We walk forward once. O(n) — vectorizing the tri-state
        # machine with flip-prevention requires conditional control flow
        # that doesn't compress cleanly into a single pandas operation,
        # so a plain numpy loop is both simpler and as fast for daily
        # data sizes (~10k bars).
        state = np.zeros(n, dtype=np.int8)
        held = 0
        cur = 0  # current state
        for t in range(n):
            new = cur
            if cur == 0:
                # Flat: only entries can fire. Long has priority over short
                # in the impossible-by-construction tie case.
                if long_entry_event[t]:
                    new = 1
                elif short_entry_event[t]:
                    new = -1
            elif cur == 1:
                # Long: exit on z-cross OR time-stop. Don't flip directly
                # to short — require one flat bar in between. This is the
                # Avellaneda-Lee no-flip rule.
                if long_exit_event[t] or (self.max_hold > 0 and held >= self.max_hold):
                    new = 0
            else:  # cur == -1
                if short_exit_event[t] or (self.max_hold > 0 and held >= self.max_hold):
                    new = 0

            if new != cur:
                # state changed: held counter restarts (1 in a new direction,
                # 0 when transitioning to flat)
                held = 1 if new != 0 else 0
            elif cur != 0:
                # state unchanged and we're in a direction: clock ticks
                held = held + 1
            else:
                # state unchanged and flat: nothing to count
                held = 0

            state[t] = new
            cur = new

        state_s = pd.Series(state, dtype=float)
        prev = state_s.shift(1, fill_value=0.0)

        long_entries = ((state_s == 1) & (prev != 1)).astype(bool)
        long_exits = ((prev == 1) & (state_s != 1)).astype(bool)
        short_entries = ((state_s == -1) & (prev != -1)).astype(bool)
        short_exits = ((prev == -1) & (state_s != -1)).astype(bool)

        return Signal(
            long_entries=long_entries.reset_index(drop=True),
            long_exits=long_exits.reset_index(drop=True),
            short_entries=short_entries.reset_index(drop=True),
            short_exits=short_exits.reset_index(drop=True),
        )
