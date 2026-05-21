"""Statistical-arbitrage pairs trading on a cointegrated leg-A / leg-B spread.

Economic thesis
---------------
Two assets that share a common economic driver (same sector, same commodity
exposure, same monetary regime) are tied together by an arbitrage relation
that is *approximately* linear. When transient flow imbalance pushes one
leg too far from the other, the spread

    s_t = log(P_A,t) - β_t · log(P_B,t)

becomes a mean-reverting series whose deviation is a tradeable signal.
This is the canonical Gatev-Goetzmann-Rouwenhorst (2006) "Pairs Trading:
Performance of a Relative-Value Arbitrage Rule" setup; the contemporary
academic foundation is Engle & Granger (1987) on cointegration. The
hedge-fund mechanics — open at ±k sigma, exit at zero, stop at ±k' sigma —
trace back to Morgan Stanley's Tartaglia desk in the late 1980s.

Why this is structurally different from anything in the repo
------------------------------------------------------------
Every other strategy here is **directional** (single-asset trend, single
asset reversion, cross-sectional momentum, risk parity). A pairs trade is
**market-neutral**: the leg-A long is roughly cancelled by the β · leg-B
short, so the strategy lives off the residual mean reversion, not the
direction of the broader market. Its equity curve has almost no overlap
with directional strategies — that's the diversification thesis.

Why we use log-prices and a rolling hedge ratio
-----------------------------------------------
- **Log-prices** make returns additive and put the spread on a
  scale-invariant footing. ``log(P) - β · log(Q)`` is dimensionless;
  ``P - β · Q`` mixes USD per unit with currency-pair levels and is
  numerically unstable when one leg is 10x the other.
- **Rolling β** lets the hedge ratio drift with regime — fixed β has the
  cointegration assumption *baked in*, which is exactly the assumption
  that fails first when central banks unsynchronize their cycles or
  a sector splinters.
- **Causal** rolling OLS at bar t uses windows ending at t-1 — execution
  is at the close of bar t, so we cannot look at t's close to compute
  the hedge ratio used for the trade entered at t.

Signal construction
-------------------
Indicators (all causal — windows end at t-1):

  - Rolling OLS β_{t-1} on log-prices over ``hedge_window`` bars.
  - Spread          s_t  = log(P_A,t) - β_{t-1} · log(P_B,t).
  - Spread mean μ_{t-1} = mean(s) over ``z_window`` ending at t-1.
  - Spread stdev sigma_{t-1} = std(s)  over ``z_window`` ending at t-1.
  - Z-score         z_t  = (s_t - μ_{t-1}) / sigma_{t-1}.

Position state machine (long the spread = long A, short β·B):

  - position 0  → 1   when z_t < -entry_z
  - position 0  → -1  when z_t >  entry_z
  - position ±1 → 0   when |z_t| < exit_z       (mean-revert exit)
  - position ±1 → 0   when |z_t| > stop_z       (regime-break stop)
  - position ±1 → 0   when holding ≥ max_hold   (time stop)

Edge cases:
  - If sigma ≤ 0 (degenerate spread), z is treated as 0 → no signal.
  - Leading NaNs from rolling are propagated; no position can open
    before both windows have filled.
  - If both entry_z and exit_z fire at the same bar (impossible by
    construction since entry_z > exit_z is enforced), entry wins.

What is intentionally *not* here
--------------------------------
- **Cointegration test gating.** Engle-Granger / Johansen tests change
  whether a pair *should* be traded, not how. We treat pair selection
  as a separate, manual step (see research/pairs_trading.md). Adding a
  rolling ADF test inside the strategy would conflate selection with
  execution and double-dip on the same data.
- **Kalman filter for β.** The literature shows Kalman matches rolling
  OLS within noise on weekly+ horizons. Rolling OLS keeps the strategy
  transparent and parameter-free.
- **Half-life-based exits.** Theoretically optimal but requires a
  reliable OU fit per bar — small samples make it noisier than a
  fixed-z exit.
- **Beta sign discipline.** β can go negative on adversarial pairs.
  We do not flip the trade — instead we treat that as a regime break
  and force flat (``allow_negative_beta=False``). Override only if the
  pair's economic linkage actually inverts (rare).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class PairsSignal:
    """Diagnostic + execution output of a pairs-trading run.

    Attributes:
        hedge_ratio: Causal β_t used at each bar (NaN until the window
            has filled).
        spread:      log(P_A) - β · log(P_B) per bar.
        zscore:      Standardized spread.
        position:    Desired position in the spread: +1 long-spread
                     (long A, short β·B), -1 short-spread, 0 flat.
        weights_a:   Per-bar dollar weight on leg A (∈ [-0.5, +0.5]).
        weights_b:   Per-bar dollar weight on leg B (∈ [-0.5, +0.5]).

    Convention: dollar-neutral, gross leverage 1.0 — when |position|=1
    we deploy 50% of equity to each leg (one long, one short), so total
    gross exposure is 100% and net exposure is 0%.
    """

    hedge_ratio: pd.Series
    spread: pd.Series
    zscore: pd.Series
    position: pd.Series
    weights_a: pd.Series
    weights_b: pd.Series


class PairsTrading:
    """Z-score pairs trading on two log-price series.

    This class does NOT inherit ``Strategy`` because the existing ABC is
    single-asset (``signals(bars) -> Signal``). A pairs trade is intrinsically
    two-leg — encoding it as a synthetic single-asset Strategy is possible
    but obscures the second leg's hedge ratio. We expose an explicit
    two-series API and a clear ``PairsSignal`` return type, mirroring the
    ``PortfolioStrategy`` precedent (which also added a sibling ABC rather
    than overload ``Strategy``).

    Args:
        hedge_window: Bars in the rolling OLS that estimates β. Typical
            FX/equity choice: 60-120. Too short → β chases noise; too
            long → β is stale through regime shifts.
        z_window: Bars in the rolling mean/std of the spread used to
            standardize. Should be ≤ hedge_window so the spread's
            *recent* dispersion sets the entry threshold, not its
            long-run dispersion (which would mis-trigger during
            volatility regime changes).
        entry_z: |z| threshold to open a position. Higher = fewer but
            cleaner trades. 2.0 is the literature default (≈ 5% tail).
        exit_z:  |z| threshold to close a winning position. Must be
            < entry_z. 0.5 captures most of the mean-revert without
            holding through chop near zero.
        stop_z:  |z| threshold to flush a losing position. Must be
            > entry_z. 4.0 is a 2-sigma buffer beyond entry.
        max_hold: Force-exit a position after this many bars regardless
            of z. 0 disables. 60 is reasonable for daily FX (pairs that
            don't revert in 3 months are usually broken).
        allow_negative_beta: If False, force flat whenever β_t ≤ 0
            (the hedge ratio sign flip indicates the cointegration is
            broken). Default False — safer.
    """

    name: str = "pairs_trading"

    def __init__(
        self,
        hedge_window: int = 90,
        z_window: int = 60,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        stop_z: float = 4.0,
        max_hold: int = 60,
        allow_negative_beta: bool = False,
    ) -> None:
        if hedge_window < 10:
            raise ValueError(f"hedge_window must be >= 10, got {hedge_window}")
        if z_window < 5:
            raise ValueError(f"z_window must be >= 5, got {z_window}")
        if not (0 < exit_z < entry_z < stop_z):
            raise ValueError(
                f"need 0 < exit_z ({exit_z}) < entry_z ({entry_z}) < stop_z ({stop_z})"
            )
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")
        self.hedge_window = int(hedge_window)
        self.z_window = int(z_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.stop_z = float(stop_z)
        self.max_hold = int(max_hold)
        self.allow_negative_beta = bool(allow_negative_beta)
        self.name = (
            f"pairs_h{hedge_window}_z{z_window}_e{entry_z:g}_x{exit_z:g}_s{stop_z:g}_m{max_hold}"
        )

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _rolling_beta(self, log_a: pd.Series, log_b: pd.Series) -> pd.Series:
        """Causal rolling OLS slope of (log_a) on (log_b).

        β_t  =  Cov_w(log_a, log_b) / Var_w(log_b)

        Window of length ``hedge_window`` ends at t; we shift by 1 in the
        caller so the value used for trading at bar t is β_{t-1}.

        Vectorized via rolling moments — no per-bar OLS call. This is the
        standard textbook identity (β = cov/var for simple regression).
        """
        w = self.hedge_window
        mean_a = log_a.rolling(w).mean()
        mean_b = log_b.rolling(w).mean()
        # E[a*b]
        ab = (log_a * log_b).rolling(w).mean()
        # E[b^2]
        bb = (log_b * log_b).rolling(w).mean()
        cov = ab - mean_a * mean_b
        var = bb - mean_b * mean_b
        beta = cov / var.replace(0.0, np.nan)
        return beta

    def _state_machine(
        self,
        z: pd.Series,
        beta_ok: pd.Series,
    ) -> pd.Series:
        """Translate z-score events into a desired position (-1 / 0 / +1).

        Path-dependent (max_hold resets), so this is a single forward scan.
        O(n). We could vectorize the no-time-stop part with ffill of a sparse
        series, but the time stop needs the bar counter — clearer to keep
        the whole thing in one loop.
        """
        n = len(z)
        pos = np.zeros(n, dtype=float)
        cur = 0.0
        held = 0
        z_arr = z.to_numpy()
        beta_arr = beta_ok.to_numpy()
        for t in range(n):
            zt = z_arr[t]
            bt = beta_arr[t]
            if not np.isfinite(zt) or not bt:
                # Cannot evaluate or β is degenerate → force flat.
                cur = 0.0
                held = 0
            elif cur == 0.0:
                if zt < -self.entry_z:
                    cur = 1.0
                    held = 1
                elif zt > self.entry_z:
                    cur = -1.0
                    held = 1
            else:
                held += 1
                time_stop = self.max_hold > 0 and held > self.max_hold
                regime_stop = abs(zt) > self.stop_z
                mean_revert = abs(zt) < self.exit_z
                if time_stop or regime_stop or mean_revert:
                    cur = 0.0
                    held = 0
            pos[t] = cur
        return pd.Series(pos, index=z.index)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def signals(self, price_a: pd.Series, price_b: pd.Series) -> PairsSignal:
        """Compute the pairs-trading signal for a pair of price series.

        Args:
            price_a: Close-price series for leg A. Index must align with B.
            price_b: Close-price series for leg B. Same length as A.

        Returns:
            ``PairsSignal`` containing diagnostics (hedge ratio, spread,
            z-score) and execution outputs (position, per-leg weights).

        Causal contract:
            For every bar t, the returned position, hedge ratio, and z-score
            depend only on price_a[0..t] and price_b[0..t]. This is verified
            by ``test_pairs_trading_no_lookahead``.
        """
        if len(price_a) != len(price_b):
            raise ValueError(f"price_a length {len(price_a)} != price_b length {len(price_b)}")
        if not price_a.index.equals(price_b.index):
            raise ValueError("price_a and price_b must share the same index")

        a = price_a.astype(float)
        b = price_b.astype(float)

        # Log-prices for additive returns and scale invariance.
        # We rely on the inputs being positive; NaNs propagate cleanly.
        log_a = np.log(a)
        log_b = np.log(b)

        # Causal rolling β: window ends at t, then we shift(1) so the value
        # we trade with at bar t was computed using data through t-1 only.
        beta_raw = self._rolling_beta(log_a, log_b)
        beta = beta_raw.shift(1)

        # Spread uses β_{t-1} but log-prices at t (we *know* log_a[t] and
        # log_b[t] at the close of bar t — we're computing the decision for
        # next bar's entry). The strategy's downstream consumer must execute
        # at close of bar t+1 (the portfolio engine does this with shift(1)).
        spread = log_a - beta * log_b

        # Z-score with causal rolling stats. shift(1) on mean/std so the
        # normalization at bar t uses only spread values up to t-1.
        mean_s = spread.rolling(self.z_window).mean().shift(1)
        std_s = spread.rolling(self.z_window).std(ddof=0).shift(1)
        std_s = std_s.where(std_s > 0, np.nan)
        z = (spread - mean_s) / std_s

        # Beta sanity: if not allowed to be negative, mask out those bars.
        beta_ok = beta.notna() if self.allow_negative_beta else beta.notna() & (beta > 0)

        position = self._state_machine(z.fillna(np.nan), beta_ok.fillna(False))

        # Dollar-neutral weights: each leg gets 0.5 of equity when active.
        # Position = +1 (long spread): long A 0.5, short β-units of B → -0.5.
        # Position = -1 (short spread): short A -0.5, long β-units of B → +0.5.
        weights_a = 0.5 * position
        weights_b = -0.5 * position

        return PairsSignal(
            hedge_ratio=beta,
            spread=spread,
            zscore=z,
            position=position,
            weights_a=weights_a,
            weights_b=weights_b,
        )
