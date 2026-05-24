"""Cointegration pairs trading (statistical arbitrage).

Economic thesis
---------------
Two economically linked instruments (KO/PEP, MA/V, AUD/NZD, NOK/SEK) share a
common stochastic driver, so the *spread* between their (log) prices is mean
reverting even though each leg individually wanders as a near-random walk.
When the spread stretches far from its recent mean we bet on convergence:
long the cheap leg, short the rich leg, hedged so the book is (beta-)neutral
to the common factor. The position pays off when the spread reverts.

This is the textbook Engle-Granger / Gatev-Goetzmann-Rouwenhorst pairs trade.
Its edge has nothing to do with market direction — it is a relative-value
play — which is exactly why it diversifies a book of long-biased momentum /
trend / risk-parity sleeves.

Why this is robust on traditional markets
-----------------------------------------
- **Market-neutral by construction.** The hedge ratio is re-estimated on a
  rolling window, so the book carries little net exposure to the shared
  factor (the sector, or "the dollar" for FX). Performance therefore does not
  ride a decade-long beta the way a long-only crypto strategy does.
- **No survivorship rocket.** Returns come from convergence of a stationary
  spread, not from a secular up-move, so the same logic that works in a bull
  tape works in a bear tape.

Implementation details
----------------------
- **Two-leg panel.** ``target_weights`` consumes a *wide* close panel with
  exactly two columns: column 0 is leg A (the "asset"), column 1 is leg B
  (the "hedge"). Reuse the existing :class:`PortfolioEngine`, which already
  supports signed (long/short) target weights via vectorbt ``from_orders``.

- **Rolling hedge ratio.** ``beta_t`` and ``alpha_t`` come from a rolling OLS
  of ``log(A)`` on ``log(B)`` over ``beta_window`` bars (closed-form via
  rolling covariance / variance). The residual spread is
  ``s_t = logA_t - alpha_t - beta_t * logB_t``. Both rolling stats use data
  through ``t`` only.

- **Z-score & state machine.** ``z_t = (s_t - mean) / std`` over ``z_window``.
  A causal state machine holds one of {long-spread, flat, short-spread}:
  enter when ``|z| >= entry_z``, exit when ``|z| <= exit_z`` (hysteresis), and
  optionally bail when ``|z| >= stop_z`` (cointegration looks broken). The
  state at ``t`` reads only ``z[:t+1]`` — never the future.

- **Causality.** Every feature is backward-looking and the engine applies a
  further ``shift(1)``, so a weight decided at the close of ``t`` is filled at
  ``t+1``. Truncating the input after bar ``t`` leaves all weights ``<= t``
  unchanged (see the look-ahead test).

- **Beta-neutral sizing.** Holding "one unit of spread" means
  ``w_A = +g/(1+beta)``, ``w_B = -g*beta/(1+beta)`` (negate to short the
  spread), where ``g = gross`` is the gross exposure budget. The portfolio
  return then tracks ``r_A - beta*r_B`` — the spread return — and gross
  exposure ``|w_A| + |w_B| = g`` never exceeds the no-leverage ceiling.
  If the rolling beta is non-positive or undefined (broken relationship) we
  stay flat rather than trade an un-hedgeable spread.
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class PairsTrading(PortfolioStrategy):
    """Rolling-hedge-ratio mean-reversion on the spread of a cointegrated pair.

    The strategy emits *signed* dollar-neutral target weights, so unlike the
    long-only convention in :class:`PortfolioStrategy` a row sums to roughly
    zero (net) with gross exposure ``gross``. The shared
    :class:`~quant.backtest.portfolio_engine.PortfolioEngine` handles the short
    leg.
    """

    name = "pairs_trading"

    def __init__(
        self,
        beta_window: int = 60,
        z_window: int = 60,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        stop_z: float | None = 4.0,
        gross: float = 1.0,
    ) -> None:
        """
        Args:
            beta_window: rolling window for the OLS hedge ratio (log A on log B).
            z_window: rolling window for the spread mean / std (z-score).
            entry_z: open a position when ``|z| >= entry_z``.
            exit_z: close when ``|z| <= exit_z``. Must be ``< entry_z`` so the
                band has hysteresis (no thrashing around a single threshold).
            stop_z: bail when ``|z| >= stop_z`` (the spread keeps diverging —
                the relationship may have broken). ``None`` disables the stop.
            gross: gross exposure budget ``|w_A| + |w_B|``. Keep ``<= 1`` for a
                no-leverage book.
        """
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
        if stop_z is not None and stop_z <= entry_z:
            raise ValueError(f"stop_z ({stop_z}) must be > entry_z ({entry_z})")
        if gross <= 0:
            raise ValueError(f"gross must be > 0, got {gross}")
        self.beta_window = int(beta_window)
        self.z_window = int(z_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.stop_z = None if stop_z is None else float(stop_z)
        self.gross = float(gross)

    # ------------------------------------------------------------------
    # Feature engineering
    # ------------------------------------------------------------------
    def _hedge_ratio(self, log_a: pd.Series, log_b: pd.Series) -> tuple[pd.Series, pd.Series]:
        """Rolling OLS of ``log_a`` on ``log_b``: returns (alpha, beta) Series.

        Closed-form simple-regression coefficients over a trailing window:
            beta  = Cov(a, b) / Var(b)
            alpha = mean(a) - beta * mean(b)
        Computed with rolling moments so each value at ``t`` uses only
        ``[t-window+1 .. t]``.
        """
        w = self.beta_window
        mean_a = log_a.rolling(w).mean()
        mean_b = log_b.rolling(w).mean()
        mean_ab = (log_a * log_b).rolling(w).mean()
        mean_bb = (log_b * log_b).rolling(w).mean()
        cov_ab = mean_ab - mean_a * mean_b
        var_b = mean_bb - mean_b * mean_b
        # Guard against a degenerate (zero-variance) hedge leg.
        beta = cov_ab / var_b.where(var_b > 0)
        alpha = mean_a - beta * mean_b
        return alpha, beta

    def _zscore(self, spread: pd.Series) -> pd.Series:
        w = self.z_window
        mu = spread.rolling(w).mean()
        sd = spread.rolling(w).std(ddof=0)
        return (spread - mu) / sd.where(sd > 0)

    def _state_machine(
        self, z: pd.Series, tradable: pd.Series
    ) -> npt.NDArray[np.float64]:
        """Causal position path over the spread: +1 long-spread, -1 short, 0 flat.

        ``tradable[t]`` gates entries (beta valid & z finite). Reads only past
        and present, so it is look-ahead free.
        """
        zv = z.to_numpy()
        ok = tradable.to_numpy()
        n = len(zv)
        pos = np.zeros(n, dtype=float)
        state = 0  # current spread position
        for i in range(n):
            zi = zv[i]
            if not ok[i] or not np.isfinite(zi):
                # Cannot evaluate / cannot hedge → force flat.
                state = 0
                pos[i] = 0.0
                continue
            if state == 0:
                if zi <= -self.entry_z:
                    state = 1  # spread cheap → long the spread
                elif zi >= self.entry_z:
                    state = -1  # spread rich → short the spread
            elif state == 1:
                stopped = self.stop_z is not None and zi <= -self.stop_z
                if stopped or zi >= -self.exit_z:
                    state = 0
            else:  # state == -1
                stopped = self.stop_z is not None and zi >= self.stop_z
                if stopped or zi <= self.exit_z:
                    state = 0
            pos[i] = float(state)
        return pos

    # ------------------------------------------------------------------
    # PortfolioStrategy API
    # ------------------------------------------------------------------
    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        if close.shape[1] != 2:
            raise ValueError(
                f"PairsTrading needs exactly 2 columns (leg A, leg B); got {list(close.columns)}"
            )
        col_a, col_b = close.columns[0], close.columns[1]
        # Only strictly-positive prices have a real log; NaN elsewhere flows
        # through the rolling stats as NaN and gates us flat.
        log_a = np.log(close[col_a].where(close[col_a] > 0))
        log_b = np.log(close[col_b].where(close[col_b] > 0))

        alpha, beta = self._hedge_ratio(log_a, log_b)
        spread = log_a - alpha - beta * log_b
        z = self._zscore(spread)

        # A pair is only tradable when the hedge ratio is positive (the legs
        # actually co-move) and finite.
        tradable = beta.notna() & (beta > 0) & z.notna()
        pos = self._state_machine(z, tradable)

        beta_arr = beta.to_numpy()
        pos_series = pd.Series(pos, index=close.index)
        # Beta-neutral sizing: gross split between the two legs by the hedge
        # ratio so the net exposure to the common factor is ~0.
        denom = 1.0 + beta_arr
        w_a = pos * self.gross / denom
        w_b = -pos * self.gross * beta_arr / denom

        w = pd.DataFrame(0.0, index=close.index, columns=close.columns)
        w[col_a] = np.where(np.isfinite(w_a), w_a, 0.0)
        w[col_b] = np.where(np.isfinite(w_b), w_b, 0.0)
        # Flat rows (pos == 0) already zero; keep explicit for clarity.
        flat = pos_series == 0.0
        w.loc[flat, col_a] = 0.0
        w.loc[flat, col_b] = 0.0
        return w
