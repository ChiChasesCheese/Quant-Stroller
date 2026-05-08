"""Cointegration-based pairs trading via z-score of the log-spread.

Economic thesis
---------------
Two assets driven by the same fundamental factor (e.g. AAPL & MSFT both
loaded on the mega-cap-tech factor; GLD & GDX both loaded on gold; KO &
PEP both loaded on US consumer staples) trade at a long-run *ratio*
that wanders within a channel set by their relative fundamentals. Short-
horizon noise — flow, retail attention, single-stock news — pushes the
ratio away from its long-run value; deeper-pocketed arbs push it back.
The classical references:

  - Gatev, Goetzmann & Rouwenhorst (2006), *Pairs Trading: Performance of
    a Relative-Value Arbitrage Rule.* The original 1962-2002 backtest.
  - Engle & Granger (1987), *Co-integration and Error Correction.* The
    statistical foundation: even when both legs are I(1) random walks,
    a linear combination can be I(0) and trade-able.
  - Avellaneda & Lee (2010), *Statistical Arbitrage in the U.S. Equities
    Market.* Z-score of OU residuals as the entry signal — exactly the
    formulation here.

The strategy is **market-neutral by construction** (dollar-neutral, beta-
hedged within the rolling window), so its return source is orthogonal to
the directional drivers behind every other strategy in this repo
(momentum, trend-following, dual momentum, BB-reversion). That matters
twice: economically it earns a different premium (compensation for
absorbing temporary mispricing, not for bearing market beta), and
operationally it diversifies the existing book — which is the principal
acceptance criterion for a new strategy.

Why we use rolling OLS instead of static β
------------------------------------------
A static β fit on the full sample is forward-looking. A rolling OLS over
the last ``coint_lookback`` log-prices is causal: at bar t we only use
data up to ``t - 1`` (the implementation forces a one-bar shift). When the
true cointegrating coefficient drifts (e.g. one company grows out of the
factor over years), the rolling fit follows; when it doesn't, a long
window (e.g. 252 days = 1 year) gives a low-variance estimate.

Why z-score instead of distance
-------------------------------
Spread distance from its mean is unitless only if you divide by spread
volatility. Otherwise a 2-cent spread on a $10 stock looks the same as a
2-cent spread on a $1000 stock. The z-score is the standard normalization;
under the OU assumption it is also the optimal entry statistic
(Avellaneda-Lee Eq. 14).

Position state machine
----------------------
Four trade-able states (per bar t, conditioned on prior state):

  - FLAT  → enter LONG-spread     when z[t-1] < -entry_z
  - FLAT  → enter SHORT-spread    when z[t-1] > +entry_z
  - LONG  → exit (back to FLAT)   when z[t-1] >= -exit_z   (mean reverted)
  - LONG  → stop (back to FLAT)   when z[t-1] <  -stop_z   (regime break)
  - SHORT → exit (back to FLAT)   when z[t-1] <=  exit_z
  - SHORT → stop (back to FLAT)   when z[t-1] >   stop_z
  - Optional time-stop: any open position older than ``max_hold`` bars
    is force-closed regardless of z. Common in stat-arb to bound exposure
    when the spread's "mean" silently drifts (regime break the test
    didn't catch).

Conventions:
  - ``entry_z > exit_z`` is required (otherwise we'd round-trip on the
    same bar via "enter at z=2, exit at z=2").
  - ``stop_z > entry_z`` is required (the stop is a regime-break safeguard,
    not an additional entry condition).
  - All thresholds are absolute z-units; the asymmetric "cheap" vs
    "expensive" sides are handled by sign.

Output: target weights
----------------------
``target_weights(close)`` returns a (ts x 2) DataFrame whose rows are
**dollar-neutral** signed weights:

      LONG-spread   :   w = (+0.5, -0.5 * β_t)
      SHORT-spread  :   w = (-0.5, +0.5 * β_t)
      FLAT          :   w = (0,    0)

Note these rows sum to a small, time-varying value (β drifts); the L1
norm is ~1.0 (the gross exposure ceiling). ``PortfolioStrategy``'s
default contract speaks of long-only weights summing to ≤ 1; this
strategy violates that *by design* — pairs trading is fundamentally
market-neutral and requires a backtester that supports shorts. Use
``quant.backtest.pair_engine.PairBacktestEngine`` (which models long
and short legs explicitly) rather than the default long-only
``PortfolioEngine``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy

LONG_SPREAD = 1.0
FLAT = 0.0
SHORT_SPREAD = -1.0


class PairsZScore(PortfolioStrategy):
    """Z-score-based mean-reversion pairs trading on a 2-asset close panel.

    Inputs to ``target_weights`` must be a (ts x 2) DataFrame with the two
    legs of the pair as columns; column order matters — ``A`` is the first
    column and ``B`` is the second. The strategy regresses
    ``log(A) ~ β · log(B)`` on a rolling window and trades the residual.
    """

    name = "pairs_zscore"

    def __init__(
        self,
        coint_lookback: int = 252,
        z_lookback: int = 60,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        stop_z: float = 4.0,
        max_hold: int = 60,
    ) -> None:
        """
        Args:
            coint_lookback: Window length for the rolling OLS that produces
                the hedge ratio β. Long enough to be statistically stable
                (1 year of daily bars is the literature default), short
                enough that a slowly drifting β can keep up. Must be ≥ 30.
            z_lookback: Window length for the rolling mean and stdev that
                normalize the spread to a z-score. Should be substantially
                shorter than ``coint_lookback`` (e.g. 60 vs 252) so the
                short-horizon mean-reversion noise dominates while the
                long-horizon hedge stays anchored. Must be ≥ 10.
            entry_z: Absolute z-score threshold for opening a position.
                ``2.0`` is the textbook value; tighter (e.g. 1.5) gives
                more trades but worse per-trade expectancy.
            exit_z: Absolute z-score threshold below which an open
                position is closed. Must be ``< entry_z``. ``0.5`` is the
                Avellaneda-Lee default — close to but not exactly at zero,
                because exiting *exactly* at the mean leaves a non-zero
                expected-value residual on the table.
            stop_z: Absolute z-score above which we *exit* a losing
                position rather than wait for reversion. Must be
                ``> entry_z``. The implicit assumption: |z| > stop_z
                signals that the cointegration has structurally broken.
            max_hold: Hard time-stop in bars. ``0`` disables. Even
                cointegrated pairs can decouple silently; this is the
                final safeguard against accidental long-term divergence.
        """
        if coint_lookback < 30:
            raise ValueError(f"coint_lookback must be >= 30, got {coint_lookback}")
        if z_lookback < 10:
            raise ValueError(f"z_lookback must be >= 10, got {z_lookback}")
        if entry_z <= 0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0:
            raise ValueError(f"exit_z must be >= 0, got {exit_z}")
        if exit_z >= entry_z:
            raise ValueError(
                f"exit_z ({exit_z}) must be < entry_z ({entry_z}); otherwise "
                "the state machine round-trips on the same bar"
            )
        if stop_z <= entry_z:
            raise ValueError(
                f"stop_z ({stop_z}) must be > entry_z ({entry_z}); otherwise "
                "the stop fires before the entry can complete"
            )
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")

        self.coint_lookback = int(coint_lookback)
        self.z_lookback = int(z_lookback)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.stop_z = float(stop_z)
        self.max_hold = int(max_hold)
        self.name = (
            f"pairs_z_{coint_lookback}_{z_lookback}_"
            f"e{entry_z:g}_x{exit_z:g}_s{stop_z:g}_h{max_hold}"
        )

    def _compute_z(self, close: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
        """Compute (z_score, beta) series, both causally shifted by one bar.

        Both series are aligned to ``close.index``. NaN where insufficient
        history exists. The returned ``z`` and ``beta`` at index t are
        guaranteed to depend only on ``close[<= t - 1]``.
        """
        if close.shape[1] != 2:
            raise ValueError(f"PairsZScore requires exactly 2 columns, got {close.shape[1]}")
        a = np.log(close.iloc[:, 0].astype(float))
        b = np.log(close.iloc[:, 1].astype(float))

        # Rolling OLS of a on b: β = Cov(a, b) / Var(b).  Computed via
        # rolling sufficient statistics so the cost is O(n) per series.
        n = self.coint_lookback
        mean_a = a.rolling(n, min_periods=n).mean()
        mean_b = b.rolling(n, min_periods=n).mean()
        cov_ab = (a * b).rolling(n, min_periods=n).mean() - mean_a * mean_b
        var_b = (b * b).rolling(n, min_periods=n).mean() - mean_b * mean_b
        beta = (cov_ab / var_b.replace(0.0, np.nan)).astype(float)

        spread = a - beta * b

        # Rolling z-score of the (already lookback-derived) spread.
        m = self.z_lookback
        spread_mean = spread.rolling(m, min_periods=m).mean()
        spread_std = spread.rolling(m, min_periods=m).std(ddof=0)
        z = ((spread - spread_mean) / spread_std.replace(0.0, np.nan)).astype(float)

        # Causal shift: trade tomorrow on signals known today. Without this,
        # we'd be using close[t] to compute weights[t] AND trade at close[t].
        return z.shift(1), beta.shift(1)

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        if close.shape[1] != 2:
            raise ValueError(f"PairsZScore requires exactly 2 columns, got {close.shape[1]}")
        n = len(close)
        if n == 0:
            return pd.DataFrame(0.0, index=close.index, columns=close.columns)

        z, beta = self._compute_z(close)
        z_arr = z.to_numpy()
        beta_arr = beta.to_numpy()

        # State machine. We loop once because the transitions are
        # path-dependent (a SHORT at t-1 can exit either to FLAT or get
        # stopped; the resulting state at t depends on the path).
        state = np.full(n, FLAT, dtype=float)
        held = 0
        cur = FLAT
        for t in range(n):
            zi = z_arr[t]
            bi = beta_arr[t]

            # If we have no signal (lookback not yet warm, or beta/sigma undefined),
            # force flat. Treat NaN as a hard "no information" signal.
            if not np.isfinite(zi) or not np.isfinite(bi):
                cur = FLAT
                held = 0
                state[t] = cur
                continue

            if cur == FLAT:
                # Suppress entries when |z| has already blown through the
                # stop band — the regime-break signal is fresh, the spread
                # may keep widening, and re-entering immediately would
                # defeat the stop's purpose.
                if abs(zi) > self.stop_z:
                    pass
                elif zi < -self.entry_z:
                    cur = LONG_SPREAD
                    held = 1
                elif zi > self.entry_z:
                    cur = SHORT_SPREAD
                    held = 1
                # else: stay flat
            elif cur == LONG_SPREAD:
                # Stop-out (regime break) takes precedence over reversion exit.
                if (
                    zi < -self.stop_z
                    or zi >= -self.exit_z
                    or (self.max_hold > 0 and held >= self.max_hold)
                ):
                    cur = FLAT
                    held = 0
                else:
                    held += 1
            else:  # cur == SHORT_SPREAD
                if (
                    zi > self.stop_z
                    or zi <= self.exit_z
                    or (self.max_hold > 0 and held >= self.max_hold)
                ):
                    cur = FLAT
                    held = 0
                else:
                    held += 1
            state[t] = cur

        # Translate state + β into dollar-neutral signed weights. We size
        # each leg at 0.5 of equity (gross exposure 1.0 ≈ 100% notional).
        w_a = np.zeros(n)
        w_b = np.zeros(n)
        long_mask = state == LONG_SPREAD
        short_mask = state == SHORT_SPREAD

        # Use beta_arr (already shifted, finite by mask construction above).
        # Cap β at ±5 to bound leverage in the rare event of a degenerate
        # rolling fit; |β| > 5 is a sign the pair has decoupled anyway and
        # the position will be flushed by the stop or time-stop.
        beta_clipped = np.clip(np.where(np.isfinite(beta_arr), beta_arr, 0.0), -5.0, 5.0)
        w_a[long_mask] = 0.5
        w_b[long_mask] = -0.5 * beta_clipped[long_mask]
        w_a[short_mask] = -0.5
        w_b[short_mask] = 0.5 * beta_clipped[short_mask]

        return pd.DataFrame({close.columns[0]: w_a, close.columns[1]: w_b}, index=close.index)
