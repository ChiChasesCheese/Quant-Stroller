"""Cointegration (Engle-Granger) pairs trading — a market-neutral stat-arb.

Economic thesis
---------------
Two assets driven by the same economic factor (a beverage duopoly, a sector
ETF and its largest constituent, two mega-cap peers) trade at a stable
long-run *ratio*. Idiosyncratic flow pushes that ratio away from equilibrium;
absent a structural break, it reverts. We do not bet on either asset's
direction — we bet that the **spread** between them mean-reverts. The position
is dollar-neutral (long one leg, short the other in the hedge ratio), so the
common market factor cancels and only the relative mispricing remains.

References:
  - Gatev, Goetzmann & Rouwenhorst (2006), "Pairs Trading: Performance of a
    Relative-Value Arbitrage Rule" — the canonical study; 2-sigma divergence entry,
    revert-to-mean exit, documented ~11% annualized before the post-2002 decay.
  - Engle & Granger (1987) — cointegration: a linear combination of two I(1)
    series can be I(0) (stationary) even when each series wanders. The hedge
    ratio is the cointegrating vector.
  - Vidyamurthy (2004), "Pairs Trading: Quantitative Methods and Analysis".

Why this complements the existing book
--------------------------------------
Every portfolio strategy already shipped (cs_momentum, dual_momentum,
risk_parity, trend_following, topk_momentum_rp, ...) is *long-biased*: it
harvests the market/beta factor and the cross-sectional momentum factor.
Their pairwise return correlations sit at 0.6-0.99. A dollar-neutral spread
trade carries ~zero net market beta, so its return stream is mechanically
orthogonal to that book — and it earns most when correlations spike and
spreads blow out (crises, vol shocks), precisely when trend/momentum whipsaw.
Diversification, not standalone Sharpe, is the reason it earns a slot.

Signal construction (all rolling, all causal)
---------------------------------------------
For each pair ``(a, b)`` we work in log prices ``x = ln Pa``, ``y = ln Pb``:

  - Rolling hedge ratio  β_t = Cov_L(x, y) / Var_L(y)        (window ``lookback``)
  - Rolling intercept    a_t = mean_L(x) - b_t * mean_L(y)
  - Spread               s_t = x_t - b_t * y_t - a_t
  - Z-score              z_t = (s_t - mean_Z(s)) / std_Z(s)  (window ``z_window``)

A *long-spread* position (``s`` is cheap) goes long A / short B; a
*short-spread* position goes short A / long B. In log space the spread return
is ``r_a - β r_b``, so the dollar-neutral hedge is weights ``(1, -β)``
normalized to a gross budget ``g``: ``w_a = g/(1+β)``, ``w_b = -g·β/(1+β)``.
We require ``β > 0`` (a genuine co-moving hedge); a non-positive rolling β
means the pair has decohered, so we stay flat.

State machine & weight freezing
-------------------------------
Entries/exits are *events*; we carry a long/flat/short state forward. Crucially
we **freeze the hedge weights at entry** and hold them until exit. Re-deriving
``(w_a, w_b)`` every bar from the drifting β would churn both legs daily and
let transaction costs eat the (already thin) edge — measured turnover drops
~3x when frozen. The clock:

      enter when |z| ≥ entry_z   (short spread if z>0, long spread if z<0)
      exit  when |z| ≤ exit_z    (reverted) OR |z| ≥ stop_z (broke; bail)

``stop_z`` is a structural-break guard: a spread that keeps widening past
``stop_z`` is more likely a regime change (M&A, index reconstitution) than a
reversion, so we cut rather than average down.

Multi-pair portfolio
--------------------
``pairs`` is a list. Each pair gets an equal slice ``g = gross / len(pairs)``
of the gross budget; per-asset weights are summed (an asset may appear in
several pairs). Diversifying across independent spreads is what lifts the
portfolio Sharpe above any single pair — standard stat-arb practice.

What is intentionally *not* here
--------------------------------
- A Kalman-filtered time-varying β. Rolling OLS is the transparent version;
  Kalman adds state we can't unit-test against closed-form values.
- Volatility targeting per pair. Equal gross is the honest baseline; a vol
  overlay (``apply_vol_target`` in ``regime.py``) can wrap this at the book
  level.
- An in-strategy ADF/Johansen cointegration gate. Pair *selection* is an
  a-priori economic decision made by the caller (which pairs to pass in); the
  ``β>0`` check is the only online decoherence guard. The research harness
  reports the Engle-Granger ADF statistic for the chosen pairs as evidence.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class CointegrationPairs(PortfolioStrategy):
    """Dollar-neutral Engle-Granger spread reversion across one or more pairs."""

    name = "coint_pairs"

    def __init__(
        self,
        pairs: list[tuple[str, str]],
        lookback: int = 90,
        z_window: int = 30,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        stop_z: float = 4.0,
        gross: float = 1.0,
    ) -> None:
        """
        Args:
            pairs: list of ``(asset_a, asset_b)`` column-name tuples to trade.
                Selection is the caller's economic decision (e.g. KO/PEP).
            lookback: rolling window for the hedge ratio b and intercept a.
            z_window: rolling window for the spread's z-score mean/std.
            entry_z: |z| threshold to open a position (Gatev default ≈ 2.0).
            exit_z: |z| threshold to close back toward the mean. Must be
                ``< entry_z``.
            stop_z: |z| threshold to bail on a position that keeps diverging
                (structural-break guard). Must be ``> entry_z``.
            gross: total gross exposure budget across all pairs, in fractions
                of equity. ``1.0`` ≈ 50% long / 50% short notional. Split
                equally across pairs.
        """
        if not pairs:
            raise ValueError("pairs must be a non-empty list of (a, b) tuples")
        for p in pairs:
            if len(p) != 2 or p[0] == p[1]:
                raise ValueError(f"each pair must be two distinct assets, got {p}")
        if lookback < 20:
            raise ValueError(f"lookback too small ({lookback}); need ≥20 for a stable β")
        if z_window < 5:
            raise ValueError(f"z_window too small ({z_window}); need ≥5")
        if not 0.0 <= exit_z < entry_z:
            raise ValueError(f"require 0 ≤ exit_z ({exit_z}) < entry_z ({entry_z})")
        if stop_z <= entry_z:
            raise ValueError(f"stop_z ({stop_z}) must exceed entry_z ({entry_z})")
        if not 0.0 < gross <= 1.0:
            raise ValueError(f"gross must be in (0, 1], got {gross}")
        self.pairs = [(str(a), str(b)) for a, b in pairs]
        self.lookback = int(lookback)
        self.z_window = int(z_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.stop_z = float(stop_z)
        self.gross = float(gross)
        self.name = f"coint_pairs_{len(self.pairs)}p_l{lookback}_z{z_window}_e{entry_z:g}"

    def _pair_zscore(self, x: pd.Series, y: pd.Series) -> tuple[pd.Series, pd.Series]:
        """Rolling hedge ratio β and spread z-score for one pair (log prices).

        Everything is backward-looking (``rolling`` ending at t), so the value
        at bar t never sees t+1 — the engine adds the execution shift on top.
        """
        beta = x.rolling(self.lookback).cov(y) / y.rolling(self.lookback).var()
        alpha = x.rolling(self.lookback).mean() - beta * y.rolling(self.lookback).mean()
        spread = x - beta * y - alpha
        mu = spread.rolling(self.z_window).mean()
        sd = spread.rolling(self.z_window).std(ddof=0)
        z = (spread - mu) / sd.replace(0.0, np.nan)
        return beta, z

    def _pair_weights(self, close: pd.DataFrame, a: str, b: str, g: float) -> pd.DataFrame:
        """Frozen-at-entry, state-machine weights for a single pair."""
        sub = close[[a, b]].dropna()
        out = pd.DataFrame(0.0, index=close.index, columns=[a, b])
        if len(sub) <= self.lookback + self.z_window:
            return out

        x = np.log(sub[a])
        y = np.log(sub[b])
        beta, z = self._pair_zscore(x, y)
        zz = z.to_numpy()
        bb = beta.to_numpy()
        n = len(sub)
        wa = np.zeros(n, dtype=float)
        wb = np.zeros(n, dtype=float)
        state = 0.0  # +1 long spread, -1 short spread, 0 flat
        cur_wa = 0.0
        cur_wb = 0.0
        for t in range(n):
            zt = zz[t]
            bt = bb[t]
            if np.isnan(zt) or np.isnan(bt):
                state, cur_wa, cur_wb = 0.0, 0.0, 0.0
            elif state == 0.0:
                if bt > 0.0:
                    if zt >= self.entry_z:
                        state = -1.0
                    elif zt <= -self.entry_z:
                        state = 1.0
                    if state != 0.0:
                        norm = g / (1.0 + bt)
                        cur_wa = state * norm
                        cur_wb = -state * bt * norm
            elif abs(zt) <= self.exit_z or abs(zt) >= self.stop_z:
                state, cur_wa, cur_wb = 0.0, 0.0, 0.0
            wa[t] = cur_wa
            wb[t] = cur_wb

        out.loc[sub.index, a] = wa
        out.loc[sub.index, b] = wb
        return out

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        g = self.gross / len(self.pairs)
        w = pd.DataFrame(0.0, index=close.index, columns=close.columns)
        for a, b in self.pairs:
            if a not in close.columns or b not in close.columns:
                continue
            wp = self._pair_weights(close, a, b, g)
            w[a] = w[a] + wp[a]
            w[b] = w[b] + wp[b]
        return w.fillna(0.0)
