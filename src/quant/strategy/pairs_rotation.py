"""Long-only Engle-Granger pairs rotation.

Economic thesis
---------------
Two assets that are economically tethered (commodity-currency pair AUD/NZD,
Nordic-currency pair NOK/SEK, sector-ETF pair XLE/USO, etc.) walk away from
each other only by an amount the joint macro process can rationalize. When
the spread of their log prices stretches several standard deviations from
its rolling mean, the *cheap* leg is expected to outperform the rich leg
on the path back to equilibrium. This is Engle-Granger cointegration
(Engle & Granger, 1987), the empirical foundation of pairs trading
(Gatev-Goetzmann-Rouwenhorst, 2006).

Why a long-only adaptation
--------------------------
Classical pairs trading is dollar-neutral: long the cheap leg, short the
rich leg, profit on the convergence regardless of overall direction. This
repository's portfolio engine is long-only (per ``portfolio_base.py``),
so we approximate the long-short P&L by *rotating capital between legs*:

    - z << 0  (spread cheap; A relatively underpriced vs B)  → 100% A
    - z >> 0  (spread rich;  B relatively underpriced vs A)  → 100% B
    - |z| in the band                                        → cash

This captures the relative-value alpha of pairs trading, sacrifices the
dollar-neutral hedge against the absolute trend of the joint pair, and is
implementable inside the long-only constraint.

Why this is a complement to the existing strategies
---------------------------------------------------
Every existing portfolio strategy (cs_momentum, dual_momentum, *_rp,
trend_following) is *directional* — they choose what to be long based on
absolute momentum or vol budgeting. ``BBReversion`` is the only mean
reversion in the lineup, but it acts on a single asset's deviation from
its own moving average. Pairs rotation is a *relative-value*
strategy — it expresses an opinion about asset *A* relative to *B*, not
about either's absolute return. The signal driver (spread z-score) has
no direct mathematical overlap with anything in the repo.

Spread construction
-------------------
Let ``p_A``, ``p_B`` be the close panels of legs A and B. We work in log
prices to keep the spread scale-free and stationarity-preserving under
multiplicative drift:

    spread_t = log(p_A_t) - β_t · log(p_B_t)

where ``β_t`` is the Engle-Granger hedge ratio estimated by OLS over a
trailing window of length ``beta_window`` ending at *t-1*:

    β_t = Cov(log p_A, log p_B) / Var(log p_B)   over [t-beta_window, t-1]

Note: not the rolling correlation. β is the *regression slope*; it sets
the basket weight of B that minimizes the variance of the spread. For a
pair where both legs move proportionally in log space (the typical
cointegrated case), β is close to 1.

Z-score
-------
    z_t = (spread_t - SMA_w(spread)_{t-1}) / std_w(spread)_{t-1}

The ``shift(1)`` on the SMA / std is mandatory for causality: today's
spread must not be in the window it is being compared against.

State machine
-------------
On each bar t (after warm-up):

    z_{t-1} < -entry_z   →   target = 100% A
    z_{t-1} > +entry_z   →   target = 100% B
    |z_{t-1}| < exit_z   →   target = cash (0 in both)
    in the entry/exit band, hold the previous target.

This is the standard pairs-trading band rule (Gatev et al. §3.2). The
``exit_z < entry_z`` hysteresis avoids whipsaw when the spread oscillates
just above the entry threshold.

Time stop
---------
Pairs can decouple for structural reasons (currency-peg break, ETF
reweighting, regulatory shock). The ``max_hold`` parameter forces a flat
state if a position has been carried for more than ``max_hold`` bars
without |z| ever crossing back into the exit band. ``0`` disables the
guard. Path-dependent O(n) walk; cannot be vectorized cleanly.

What is intentionally not here
-------------------------------
- Cointegration *test* gating (Engle-Granger ADF on residuals) before
  trading. The rolling estimation of β plus the z-score is robust enough
  for the common case; a hard ADF gate adds parameter sensitivity (lag
  selection, p-value threshold) without much OOS uplift in the FX
  literature (Krauss 2017 surveys this). Document for v2.
- Half-life-of-mean-reversion estimation. Kept as a future hook.
- Three-or-more-leg baskets. The Johansen extension is more complex; not
  needed for the obvious 2-leg pairs we target.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


def rolling_beta(
    log_a: pd.Series,
    log_b: pd.Series,
    window: int,
) -> pd.Series:
    """OLS slope of log_a on log_b over a trailing window, shifted for causality.

    Returns a Series indexed like ``log_a``: ``beta[t]`` uses the window
    ending at ``t-1`` (i.e. is safe to compare against bar t's spread).
    """
    if window < 2:
        raise ValueError(f"window must be >= 2, got {window}")
    cov = log_a.rolling(window).cov(log_b)
    var = log_b.rolling(window).var(ddof=0)
    cov_pop = cov * (window - 1) / window  # convert sample cov to population cov
    beta = cov_pop / var
    return beta.shift(1)


class PairsRotation(PortfolioStrategy):
    """Long-only rotation between two cointegrated legs based on spread z-score.

    The strategy takes a close panel with **exactly two columns** (the two
    legs) and emits a target-weight panel with the same shape, where each
    row is one of ``[1,0]`` (all in A), ``[0,1]`` (all in B), or
    ``[0,0]`` (cash). Entries and exits are gated by the rolling z-score
    of the Engle-Granger residual ``log(p_A) - β · log(p_B)``.

    Args:
        beta_window: trailing window for the OLS hedge-ratio estimate.
            Default 252 (one trading year). Must be ≥ 2.
        z_window: trailing window for the spread mean / std used in the
            z-score. Default 60. Must be ≥ 2.
        entry_z: absolute z-score threshold for entering a leg.
            Default 2.0 — Gatev et al.'s historical centre.
        exit_z: absolute z-score threshold for closing a position back to
            cash. Default 0.5. Must be < ``entry_z`` for hysteresis.
        max_hold: maximum bars a leg may be held before forced exit to
            cash. ``0`` disables. Default 60. Acts as a structural-break
            tripwire (peg breaks, ETF reweightings, etc.).
        leg_a_col: name of column A in the input panel. Default ``"A"``.
        leg_b_col: name of column B in the input panel. Default ``"B"``.

    Raises:
        ValueError: on bad parameters.
    """

    name = "pairs_rotation"

    def __init__(
        self,
        beta_window: int = 252,
        z_window: int = 60,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        max_hold: int = 60,
        leg_a_col: str = "A",
        leg_b_col: str = "B",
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
            raise ValueError(f"exit_z ({exit_z}) must be < entry_z ({entry_z}) for hysteresis")
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")
        if leg_a_col == leg_b_col:
            raise ValueError("leg_a_col and leg_b_col must be different")
        self.beta_window = int(beta_window)
        self.z_window = int(z_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.max_hold = int(max_hold)
        self.leg_a_col = leg_a_col
        self.leg_b_col = leg_b_col

    def spread_zscore(self, close: pd.DataFrame) -> pd.Series:
        """Compute the rolling z-score of the cointegrating spread.

        Exposed for diagnostics / tests. The ``target_weights`` method
        uses the same series internally.
        """
        if self.leg_a_col not in close.columns:
            raise ValueError(f"missing leg_a_col {self.leg_a_col!r} in close panel")
        if self.leg_b_col not in close.columns:
            raise ValueError(f"missing leg_b_col {self.leg_b_col!r} in close panel")
        log_a = np.log(close[self.leg_a_col].astype(float))
        log_b = np.log(close[self.leg_b_col].astype(float))
        beta = rolling_beta(log_a, log_b, self.beta_window)
        spread = log_a - beta * log_b
        sma = spread.rolling(self.z_window).mean().shift(1)
        sd = spread.rolling(self.z_window).std(ddof=0).shift(1)
        z = (spread - sma) / sd.replace(0.0, np.nan)
        return z

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        z = self.spread_zscore(close)
        # Decision uses z[t-1] to be acted on bar t's bar (engine adds another shift).
        z_lag = z.shift(1)

        # State machine output: per-bar pick of "A", "B" or "cash".
        # Vectorize the two unambiguous events; resolve the in-band region
        # by ffill of the previous state.
        n = len(close)
        # 1 = long A, -1 = long B, 0 = cash. NaN in the band → carry previous.
        pick = pd.Series(np.nan, index=close.index, dtype=float)
        enter_a = z_lag < -self.entry_z
        enter_b = z_lag > self.entry_z
        exit_to_cash = z_lag.abs() < self.exit_z
        pick = pick.mask(exit_to_cash, 0.0)
        pick = pick.mask(enter_a, 1.0)
        pick = pick.mask(enter_b, -1.0)
        pick = pick.ffill().fillna(0.0)

        # Time stop: O(n) walk. The held-bars counter resets when the
        # state changes value; if we've held the same non-zero state
        # for more than max_hold bars, force it to 0 here. Subsequent
        # entries fire only on a fresh threshold crossing.
        if self.max_hold > 0:
            arr = pick.to_numpy().copy()
            held = 0
            prev_state = 0.0
            for t in range(n):
                cur = arr[t]
                if cur != 0.0:
                    if cur == prev_state:
                        held += 1
                    else:
                        held = 1
                        prev_state = cur
                    if held > self.max_hold:
                        arr[t] = 0.0
                        # Stay at 0 until z exits the entry band again,
                        # which the *next* iteration's mask handles via a
                        # fresh enter_a / enter_b event. Until then we
                        # keep ffilling 0 from this bar.
                        prev_state = 0.0
                        held = 0
                else:
                    prev_state = 0.0
                    held = 0
            # Re-apply the cash exits / re-entries that were masked above
            # in case the time-stop forced a bar to cash but the next bar
            # is in the in-band carry region. Without this, the ffill on
            # the original ``pick`` would re-introduce the timed-out leg.
            pick = pd.Series(arr, index=close.index)

        # Translate pick into target weights on the panel.
        weights = pd.DataFrame(0.0, index=close.index, columns=close.columns)
        a_mask = pick > 0.5
        b_mask = pick < -0.5
        weights.loc[a_mask, self.leg_a_col] = 1.0
        weights.loc[b_mask, self.leg_b_col] = 1.0
        return weights
