"""Cointegration pairs trading — market-neutral statistical arbitrage.

Economic thesis
---------------
Two assets driven by the same economic factor (two beverage majors, two
payment networks, two money-center banks, two commodity currencies) trade
as noisy multiples of one another. The *spread* between their (log) prices
is stationary: it wanders but is pulled back to a long-run mean. Trading it
is the canonical statistical-arbitrage play (Gatev-Goetzmann-Rouwenhorst
2006, "Pairs Trading: Performance of a Relative-Value Arbitrage Rule";
Engle-Granger 1987 for the cointegration formalism; Vidyamurthy 2004 for
the practitioner's recipe). When the spread stretches far from its mean we
short the rich leg and buy the cheap leg; when it snaps back we book the
convergence.

Why this earns a slot next to the existing book
------------------------------------------------
Every strategy already shipped — SMA crossover, Donchian trend-following,
cross-sectional / dual / tilted momentum, risk parity, regime, and even
the BBReversion mean-reverter — is *directionally long the asset* (or, for
BBReversion, long-or-flat). Their P&L lives or dies on whether the
underlying goes up. A dollar-neutral, beta-hedged pairs book has ~zero net
market exposure by construction: each long leg is funded by a short leg of
matched factor exposure. Its returns come from *relative* mispricing, not
from market direction, so its equity-curve correlation with every
procyclical strategy in the repo is mechanically near zero. That is exactly
the diversification the acceptance criteria reward, and it is why a pairs
book historically makes money in the very drawdowns (2008, 2022) where
long-biased systems bleed.

Signal construction (all strictly causal)
------------------------------------------
For each configured pair (A, B), on log prices ``a = ln P_A``, ``b = ln P_B``:

  - **Hedge ratio.**  ``beta_t = Cov_w(a, b) / Var_w(b)`` over a rolling
    window of ``beta_window`` bars, then ``shift(1)``. This is the slope of
    the rolling OLS of ``a`` on ``b`` — the number of (log) units of B that
    neutralizes one (log) unit of A. The shift means ``beta_t`` is known by
    the close of t-1.

  - **Spread.**  ``s_t = a_t - beta_t * b_t``. Uses prices at t (known at
    the close of t) and a hedge ratio fit on data through t-1. Stationary if
    the pair is cointegrated.

  - **Z-score.**  ``z_t = (s_t - mean_w(s)_{t-1}) / std_w(s)_{t-1}`` over a
    rolling window of ``z_window`` bars. The rolling moments are
    ``shift(1)``-ed so the normalization band at t reflects only history.

Position state machine (per pair, long/short/flat on the *spread*)
------------------------------------------------------------------
  - ``z < -entry_z``  →  spread cheap → **long spread**  (long A, short B)
  - ``z > +entry_z``  →  spread rich  → **short spread** (short A, long B)
  - ``|z| < exit_z``  →  converged    → **flat**
  - ``|z| > stop_z``  →  the spread has blown through the band instead of
    reverting: treat it as a likely cointegration break and **flat** out.
    Without this stop a permanently de-cointegrating pair (a merger, a
    fraud, a regime change) bleeds without limit — the classic way pairs
    desks blow up.
  - otherwise carry the previous state.

A pair with a non-positive rolling hedge ratio is held **flat**: a negative
beta means the two legs would both be long, which is not a hedge — the
cointegration premise has broken and we stand aside.

Weight construction (dollar-/beta-neutral, capital-bounded)
-----------------------------------------------------------
A long-spread position holds ``+1`` unit of A against ``-beta`` units of B,
so the P&L tracks the spread change ``d s`` and is first-order insensitive
to a common move in both legs. Each pair's gross exposure is normalized to
``gross / n_pairs`` (split across ``1 + |beta|`` of leg notional), so the
whole book's gross is ``≤ gross`` regardless of how many pairs fire at once.
Weights are emitted into the full column space of the input panel; a ticker
appearing in two pairs simply has its leg weights summed.

The ``PortfolioStrategy`` contract nominally describes long-only weights in
``[0, 1]``; this strategy deliberately emits **signed, net-≈0** weights. The
``PortfolioEngine`` (vectorbt ``from_orders`` with ``size_type='targetpercent'``,
``cash_sharing=True``) executes negative target weights as short positions,
which is verified by the engine's own short-side handling. Gross stays
bounded by ``gross`` so the book is never levered beyond the cash base.

What is intentionally *not* here
--------------------------------
- **In-sample pair selection.** Pairs are supplied by the caller on
  *economic* grounds (same industry / same factor). We never scan the panel
  for the most-cointegrated pairs on the full sample — that is the textbook
  way to manufacture a backtest that does not survive out of sample.
- **Kalman-filtered hedge ratio.** A rolling-OLS beta is the transparent,
  auditable baseline; a Kalman/state-space beta adapts faster but adds two
  unobserved tuning knobs. Left as a documented upgrade.
- **Half-life-based holding caps / vol targeting.** The z-stop plays the
  role of a risk cap here; explicit Ornstein-Uhlenbeck half-life sizing is a
  natural extension but multiplies the parameter surface.
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


def rolling_hedge_ratio(a: pd.Series, b: pd.Series, window: int) -> pd.Series:
    """Rolling OLS slope of ``a`` on ``b`` (``Cov_w(a,b) / Var_w(b)``).

    Returned series is **not** shifted — callers that want a causal hedge
    ratio for bar t must ``shift(1)``. Bars with an undefined window
    (insufficient history or zero variance) are NaN.
    """
    cov = a.rolling(window).cov(b)
    var = b.rolling(window).var()
    return cov / var.replace(0.0, np.nan)


def spread_zscore(
    a: pd.Series, b: pd.Series, beta_window: int, z_window: int
) -> tuple[pd.Series, pd.Series]:
    """Causal hedge ratio, spread and z-score for a single log-price pair.

    Returns ``(beta, z)`` aligned to the input index. ``beta`` is the
    shifted rolling hedge ratio; ``z`` is the spread standardized by its
    own shifted rolling moments. Both use only information available at or
    before each bar.
    """
    beta = rolling_hedge_ratio(a, b, beta_window).shift(1)
    spread = a - beta * b
    mu = spread.rolling(z_window).mean().shift(1)
    sd = spread.rolling(z_window).std(ddof=0).shift(1)
    z = (spread - mu) / sd.replace(0.0, np.nan)
    return beta, z


class PairsTrading(PortfolioStrategy):
    """Beta-hedged, dollar-neutral basket of cointegration pairs."""

    name = "pairs_trading"

    def __init__(
        self,
        pairs: list[tuple[str, str]],
        beta_window: int = 60,
        z_window: int = 60,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        stop_z: float = 4.0,
        gross: float = 1.0,
    ) -> None:
        """
        Args:
            pairs: economically-motivated ``(leg_a, leg_b)`` column-name pairs.
                Pairs whose columns are absent from the panel are skipped.
            beta_window: rolling window for the OLS hedge ratio.
            z_window: rolling window for spread mean/stdev (the entry band).
            entry_z: |z| threshold to open a position.
            exit_z: |z| threshold to close back to flat (mean reached).
            stop_z: |z| beyond which we bail out (suspected cointegration
                break). Must exceed ``entry_z``.
            gross: total gross exposure cap across all pairs (1.0 = book is
                never levered past the cash base).
        """
        if not pairs:
            raise ValueError("pairs must be a non-empty list of (a, b) tuples")
        for p in pairs:
            if len(p) != 2 or p[0] == p[1]:
                raise ValueError(f"each pair must be two distinct symbols, got {p!r}")
        if beta_window < 5:
            raise ValueError(f"beta_window must be >= 5, got {beta_window}")
        if z_window < 5:
            raise ValueError(f"z_window must be >= 5, got {z_window}")
        if entry_z <= 0 or exit_z < 0:
            raise ValueError("entry_z must be > 0 and exit_z >= 0")
        if exit_z >= entry_z:
            raise ValueError("exit_z must be < entry_z (band must straddle the mean)")
        if stop_z <= entry_z:
            raise ValueError("stop_z must be > entry_z")
        if gross <= 0:
            raise ValueError(f"gross must be > 0, got {gross}")
        self.pairs = [(str(a), str(b)) for a, b in pairs]
        self.beta_window = int(beta_window)
        self.z_window = int(z_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.stop_z = float(stop_z)
        self.gross = float(gross)

    def _pair_state(self, z: pd.Series) -> npt.NDArray[np.float64]:
        """Vectorized-prefix + O(n) carry: map a z-score series to spread
        positions in {-1, 0, +1}. Path-dependent (state carries), so the
        scan is unavoidable; a numpy buffer keeps it tight."""
        zv = z.to_numpy()
        n = len(zv)
        state = np.zeros(n, dtype=float)
        cur = 0.0
        for t in range(n):
            zt = zv[t]
            if not np.isfinite(zt):
                # No usable signal (warm-up / data gap): hold flat-ward only
                # by carrying; never open on a NaN.
                state[t] = cur
                continue
            if abs(zt) > self.stop_z:
                cur = 0.0  # cointegration-break stop
            elif cur == 0.0:
                if zt < -self.entry_z:
                    cur = 1.0  # spread cheap → long spread
                elif zt > self.entry_z:
                    cur = -1.0  # spread rich → short spread
            elif abs(zt) < self.exit_z:
                cur = 0.0  # converged
            state[t] = cur
        return state

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        active = [(a, b) for a, b in self.pairs if a in close.columns and b in close.columns]
        w = pd.DataFrame(0.0, index=close.index, columns=close.columns, dtype=float)
        if not active:
            return w

        per_pair_gross = self.gross / len(active)
        log_px = np.log(close.where(close > 0.0))

        for a, b in active:
            la, lb = log_px[a], log_px[b]
            beta, z = spread_zscore(la, lb, self.beta_window, self.z_window)
            state = self._pair_state(z)

            beta_v = beta.to_numpy()
            valid = np.isfinite(beta_v) & (beta_v > 0.0)
            # Leg notionals: +1 unit A vs -beta units B (beta-neutral). Scale
            # so per-pair gross = per_pair_gross. Flat whenever beta invalid.
            denom = 1.0 + np.abs(beta_v)
            scale = np.where(valid, per_pair_gross / denom, 0.0)
            wa = state * scale
            wb = state * (-beta_v) * scale
            wa = np.where(valid, wa, 0.0)
            wb = np.where(valid, wb, 0.0)
            # A leg with a NaN price at t can't be traded — flat both legs.
            tradable = close[a].notna().to_numpy() & close[b].notna().to_numpy()
            wa = np.where(tradable, wa, 0.0)
            wb = np.where(tradable, wb, 0.0)

            w[a] = w[a].to_numpy() + wa
            w[b] = w[b].to_numpy() + wb

        return w
