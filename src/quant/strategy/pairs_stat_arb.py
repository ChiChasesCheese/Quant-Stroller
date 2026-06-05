"""Statistical-arbitrage pairs trading on a cointegrated pair (Engle-Granger).

Economic thesis
---------------
Two assets driven by the same fundamental factor (same sector, same currency
bloc, same payoff structure) often share a stationary long-run relationship:
their *log-prices* are cointegrated even when individually I(1). When the
spread between them deviates from its long-run equilibrium, mean reversion is
expected — buying the cheap leg and shorting the rich leg captures the
convergence.

Classical references:

  - Gatev, Goetzmann, Rouwenhorst (2006), "Pairs Trading: Performance of a
    Relative-Value Arbitrage Rule" — the canonical empirical paper. ~11% per
    annum on US stocks 1962-2002 with a simple ±2-sigma rule and 6-month
    formation period.
  - Vidyamurthy (2004), "Pairs Trading: Quantitative Methods and Analysis"
    — practitioner reference, hedge ratio via cointegration regression.
  - Avellaneda & Lee (2010), "Statistical Arbitrage in the US Equities
    Market" — generalized stat-arb on residuals from a factor model. Our
    construction is the two-asset special case.
  - Engle & Granger (1987) for the cointegration theory.

Why this complements the existing book
--------------------------------------
The repository already ships momentum (procyclical, factor-tilted) and
mean-reversion-around-a-rising-MA (BBReversion). Both depend on directional
beta to the market. A market-neutral pair trade earns its slot for three
reasons:

  - **Zero net beta by construction**: dollar-long leg cancels dollar-short
    leg, so the P&L is uncorrelated with the underlying market direction.
    Should survive 2022 (broad equity drawdown) without giving back.
  - **Different return distribution**: many small winners, few losers when
    cointegration breaks. The risk profile (left tail = cointegration
    regime shift) is orthogonal to momentum's risk profile (left tail =
    trend reversal whipsaw).
  - **Statistical, not behavioural, edge**: the alpha source is convergence
    of a stationary spread, not anchoring or sentiment.

Signal construction (all rolling, all causal)
---------------------------------------------

Let ``a = log(close_A)`` and ``b = log(close_B)``.

  1. Rolling hedge ratio over ``hedge_window`` bars:
         beta_t = cov(a, b)_t / var(b)_t

     This is the OLS slope of a on b (with intercept implicitly absorbed
     by the z-score step below). Closed-form, vectorized via pandas
     ``rolling.cov`` / ``rolling.var``. Bars without enough history get
     NaN — the engine treats those as zero weight.

  2. Spread:
         S_t = a_t - beta_t * b_t

  3. z-score over ``z_window`` bars:
         z_t = (S_t - rolling_mean(S, z_window)_t) /
                rolling_std(S, z_window)_t

     The intercept term alpha from the cointegration regression is absorbed
     into the rolling mean of S — no separate estimation needed.

Position state machine
----------------------
Events (vectorized):
  - long-spread enter   : z_t < -entry_z   (spread is below equilibrium)
  - short-spread enter  : z_t > +entry_z   (spread is above equilibrium)
  - exit                : |z_t| < exit_z   (spread reverted)  OR
                          |z_t| > stop_z   (cointegration likely broken)

State (sign of current position; ``+1`` = long-spread, ``-1`` = short-spread,
``0`` = flat) is the standard ffill scan over the events with priority:
stop-out > revert-exit > entry. Long-spread takes precedence over short-spread
when both fire on the same bar (impossible by construction given entry_z > 0).

Causality: all of cov, var, mean, std use trailing windows. The position
state at bar ``t`` is derived from indicators computed strictly from
prices observable by end-of-day ``t``. ``PortfolioEngine.run`` shifts
weights by one bar so the actual fill is at the close of ``t+1`` — the
strategy never has to remember to shift.

Translating state to target weights
-----------------------------------
Long-spread: long A by ``+x``, short B by ``-beta*x``. To make the gross
exposure (|long $| + |short $|) equal to ``gross_target``, pick
``x = gross_target / (1 + beta)``:

    w_A =  sign * gross_target / (1 + beta)
    w_B = -sign * beta * gross_target / (1 + beta)

Here ``sign = +1`` for long-spread, ``-1`` for short-spread, ``0`` flat.
Net dollar exposure is zero by construction. Gross exposure is
``gross_target`` exactly (1.0 by default = 100% gross, ~0% net).

Hedge-ratio sanity guards
-------------------------
- ``beta <= 0`` is treated as "cointegration broken, do not trade": the pair's
  short-run dynamic has flipped sign. Flat weight that bar.
- ``beta > beta_max`` (default 10) is capped to ``beta_max``. Without the cap a
  near-zero ``var(b)`` makes ``beta`` explode and the short leg blows out the
  gross-exposure target.

What is intentionally not here
------------------------------
- **Pair selection / formation period**: the strategy operates on a *given*
  pair. Selecting cointegrated pairs from a universe is a separate concern
  (Engle-Granger ADF on residuals, Johansen, distance metric). We keep that
  outside the strategy so the same engine works whether you pick pairs via
  economic intuition (AAPL/MSFT) or via a screen.
- **Multi-pair portfolio**: the class is single-pair. To run several pairs,
  instantiate one per pair and aggregate equity curves at the research
  level.
- **Half-life-aware exit**: a true Ornstein-Uhlenbeck calibration would
  compute mean-reversion half-life and size accordingly. The ±sigma rule
  is robust to mis-specification and has the longest paper trail
  (Gatev-Goetzmann-Rouwenhorst).
- **Asymmetric stop / take-profit**: covered by ``stop_z`` and ``exit_z``
  being independent parameters.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class PairsStatArb(PortfolioStrategy):
    """Engle-Granger style pair trade on a fixed 2-asset close panel.

    Returns target weights with a non-positive net (``w_A + w_B = 0``) but
    a gross of ``gross_target`` while a trade is open. The host engine
    must accept negative target weights — :class:`PortfolioEngine` does.
    """

    name = "pairs_stat_arb"

    def __init__(
        self,
        hedge_window: int = 90,
        z_window: int = 30,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        stop_z: float = 4.0,
        gross_target: float = 1.0,
        beta_max: float = 10.0,
        min_history: int | None = None,
    ) -> None:
        """
        Args:
            hedge_window: rolling OLS window (bars) for the hedge ratio beta.
                Should be long enough to be statistically stable (60-180 days
                for daily bars; literature defaults to 6 months ≈ 126).
            z_window: rolling window (bars) for the spread's z-score.
                Should be shorter than ``hedge_window`` so the z-score
                reacts to recent dispersion while beta stays smooth (20-60
                days typical).
            entry_z: enter a pair trade when ``|z_t| > entry_z``. Classic
                rule is 2.0 (Gatev-Goetzmann-Rouwenhorst).
            exit_z: exit when ``|z_t| < exit_z``. Use a small positive
                number (not zero) to suppress chatter near the mean.
            stop_z: stop-out when ``|z_t| > stop_z`` — interpreted as
                cointegration regime shift. Pick well above ``entry_z``
                (4-6).
            gross_target: total gross exposure while a trade is open
                (|w_A| + |w_B|). 1.0 = 100 % gross / 0 % net.
            beta_max: cap on |beta| to suppress hedge blowups when var(B) is
                near zero.
            min_history: bars of close history required before the
                strategy produces any signal. Default = ``hedge_window``.
        """
        if hedge_window < 5:
            raise ValueError(f"hedge_window must be >= 5, got {hedge_window}")
        if z_window < 2:
            raise ValueError(f"z_window must be >= 2, got {z_window}")
        if z_window > hedge_window:
            raise ValueError(f"z_window ({z_window}) must be <= hedge_window ({hedge_window})")
        if entry_z <= 0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0:
            raise ValueError(f"exit_z must be >= 0, got {exit_z}")
        if exit_z >= entry_z:
            raise ValueError(
                f"exit_z ({exit_z}) must be < entry_z ({entry_z}); "
                "otherwise entry and exit can fire on the same bar"
            )
        if stop_z <= entry_z:
            raise ValueError(f"stop_z ({stop_z}) must be > entry_z ({entry_z})")
        if gross_target <= 0:
            raise ValueError(f"gross_target must be > 0, got {gross_target}")
        if beta_max <= 0:
            raise ValueError(f"beta_max must be > 0, got {beta_max}")
        if min_history is not None and min_history < hedge_window:
            raise ValueError(
                f"min_history ({min_history}) must be >= hedge_window ({hedge_window})"
            )

        self.hedge_window = int(hedge_window)
        self.z_window = int(z_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.stop_z = float(stop_z)
        self.gross_target = float(gross_target)
        self.beta_max = float(beta_max)
        self.min_history = int(min_history) if min_history is not None else int(hedge_window)

    # ------------------------------------------------------------------
    # Internal helpers — exposed for testing.
    # ------------------------------------------------------------------

    def _hedge_ratio(self, log_a: pd.Series, log_b: pd.Series) -> pd.Series:
        """Rolling OLS slope beta_t = cov(a, b) / var(b) over ``hedge_window``.

        Implemented via pandas rolling primitives — strictly causal. NaN
        until ``hedge_window`` bars of joint history exist.
        """
        cov_ab = log_a.rolling(self.hedge_window, min_periods=self.hedge_window).cov(log_b)
        var_b = log_b.rolling(self.hedge_window, min_periods=self.hedge_window).var()
        # var_b == 0 implies a degenerate constant series. Replace with NaN
        # so beta is NaN, not ±inf.
        beta = cov_ab / var_b.where(var_b > 0)
        return beta

    def _spread_zscore(
        self,
        log_a: pd.Series,
        log_b: pd.Series,
        beta: pd.Series,
    ) -> pd.Series:
        """Z-score of the spread S_t = log_A_t - beta_t * log_B_t over ``z_window``."""
        spread = log_a - beta * log_b
        mean = spread.rolling(self.z_window, min_periods=self.z_window).mean()
        std = spread.rolling(self.z_window, min_periods=self.z_window).std(ddof=0)
        z = (spread - mean) / std.where(std > 0)
        return z

    @staticmethod
    def _state_machine(
        z: np.ndarray[tuple[int], np.dtype[np.float64]],
        entry_z: float,
        exit_z: float,
        stop_z: float,
    ) -> np.ndarray[tuple[int], np.dtype[np.int8]]:
        """Vectorized-friendly ffill loop. Output: state ∈ {-1, 0, +1}.

        +1 = long-spread (A long, B short). -1 = short-spread (A short,
        B long). 0 = flat. Priority order: stop-out > revert-exit > entry.
        Long-spread takes priority over short-spread on the rare same-bar
        event (impossible if entry_z > 0).
        """
        n = z.shape[0]
        state = np.zeros(n, dtype=np.int8)
        cur: int = 0
        for t in range(n):
            zt = z[t]
            if np.isnan(zt):
                state[t] = cur
                continue
            azt = abs(zt)
            if cur != 0:
                if azt > stop_z or azt < exit_z:
                    cur = 0
            else:
                if azt <= stop_z:
                    if zt < -entry_z:
                        cur = 1
                    elif zt > entry_z:
                        cur = -1
            state[t] = cur
        return state

    # ------------------------------------------------------------------
    # PortfolioStrategy API
    # ------------------------------------------------------------------

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        if close.shape[1] != 2:
            raise ValueError(
                f"PairsStatArb requires exactly 2 columns (A, B); got "
                f"{close.shape[1]}: {list(close.columns)}"
            )

        out = pd.DataFrame(0.0, index=close.index, columns=close.columns)

        col_a, col_b = close.columns[0], close.columns[1]
        price_a = close[col_a].astype(float)
        price_b = close[col_b].astype(float)

        # Need strictly positive prices for log. Drop rows where either
        # series is non-positive or NaN — those bars produce zero weight.
        valid = (price_a > 0) & (price_b > 0) & price_a.notna() & price_b.notna()
        log_a = np.log(price_a.where(valid))
        log_b = np.log(price_b.where(valid))

        beta = self._hedge_ratio(log_a, log_b)
        # Cap beta at ±beta_max so the gross-exposure normalisation cannot blow up.
        beta_capped = beta.clip(lower=-self.beta_max, upper=self.beta_max)

        z = self._spread_zscore(log_a, log_b, beta_capped)

        # Suppress signals while beta is non-positive (sign-flipped relationship)
        # or before we have enough history.
        bar_idx = np.arange(len(close))
        warmup_mask = pd.Series(bar_idx >= self.min_history, index=close.index)
        usable = warmup_mask & (beta_capped > 0)
        z = z.where(usable)

        state_arr = self._state_machine(
            z.to_numpy(),
            entry_z=self.entry_z,
            exit_z=self.exit_z,
            stop_z=self.stop_z,
        )
        state = pd.Series(state_arr, index=close.index, dtype=float)

        # Dollar-neutral leg sizing. While flat we leave weights at 0.
        # When in a trade: w_a = sign * G / (1 + beta), w_b = -sign * beta * G / (1 + beta).
        denom = 1.0 + beta_capped
        # Only meaningful where denom > 0 (which it is when beta_capped > -1).
        w_a = state * self.gross_target / denom
        w_b = -state * beta_capped * self.gross_target / denom

        # Where we are flat, force exact zeros regardless of beta NaN/inf.
        flat = state == 0
        w_a = w_a.where(~flat, other=0.0).fillna(0.0)
        w_b = w_b.where(~flat, other=0.0).fillna(0.0)

        out[col_a] = w_a.to_numpy()
        out[col_b] = w_b.to_numpy()
        return out
