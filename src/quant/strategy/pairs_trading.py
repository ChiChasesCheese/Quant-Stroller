"""Cointegration-based pairs trading on two close-correlated assets.

Economic thesis
---------------
Two assets driven by a common stochastic factor — same index, same sector,
same monetary regime — share a long-run linear relationship even when each
price series is itself a non-stationary random walk. Engle-Granger (1987)
formalized this as **cointegration**: if ``log P_A`` and ``log P_B`` are
each integrated of order 1, but a linear combination
``s_t = log P_A - β · log P_B`` is *stationary*, then the spread ``s_t``
mean-reverts even though the legs do not.

Classical pairs trades — Gatev-Goetzmann-Rouwenhorst (2006) "Pairs Trading:
Performance of a Relative-Value Arbitrage Rule" — exploit this by
shorting overvalued legs / longing undervalued legs whenever the spread
deviates more than a threshold from its mean, and unwinding when it
reverts. The strategy is **market-neutral**: as long as the hedge ratio
is right, broad market direction nets out. That is why this slot is
worth taking even when the repo already ships eight directional
strategies — the equity-curve correlation against any of them is
mechanically near zero in well-cointegrated regimes.

Why SPY-QQQ (and SPY-IWM) is the right primary universe here
------------------------------------------------------------
- Both are highly liquid US equity index ETFs. Their secular driver
  (US corporate earnings + Fed liquidity) is identical, but their
  sector composition differs — QQQ is tech-heavy, SPY is broad, IWM
  is small-cap. The *spread* therefore captures sector-rotation
  premium / discount, which mean-reverts.
- The cointegration relationship is robust across multiple regimes
  (dot-com, GFC, ZIRP, COVID), satisfying the structural-break
  resistance you want before trading the relationship.
- Crypto pairs (BTC-ETH) are interesting and *appear* cointegrated, but
  the relationship breaks on every alt-season and reforms after — too
  unstable to be the primary validation. Crypto is reported in this
  module's research note only as a robustness appendix, per the task
  brief.

Why not just trade the residual on a single asset (Bollinger / RSI)?
- BB-reversion already ships in this repo (regime-conditioned). The
  pair-spread has a different statistical property: it is stationary
  *by construction* under cointegration, whereas a single-asset price
  is at best **locally** mean-reverting around a slow trend.
- Market-neutral PnL means the strategy makes money in a flat regime,
  a bull regime, AND a bear regime, conditional on the cointegrating
  relationship holding. Directional strategies cannot match this in a
  bear market without an explicit short overlay.

Signal construction
-------------------
At each bar ``t`` we compute (all rolling, all causal, all ``shift(1)``):

  1. **Rolling hedge ratio β_t** — OLS slope of ``log P_A`` on
     ``log P_B`` over the trailing ``coint_window`` bars. We use log
     prices, not raw prices, because the variance of log returns is
     stationary even when the variance of price-level returns scales
     with the level itself.

  2. **Spread**     s_t = log P_A,t - β_{t-1} · log P_B,t
     Using last-bar β to avoid the same-bar β appearing in the
     definition of the same-bar spread, which would be a subtle peek.

  3. **Spread mean and stdev** over a ``z_window``-bar trailing window
     of past spreads (``z_window <= coint_window`` is typical so that
     the mean reflects the same regime the cointegration was estimated
     on).

  4. **Z-score** z_t = (s_t - mu_{t-1}) / sigma_{t-1}, with sigma replaced by
     NaN where it is zero (constant-spread degenerate case).

Position rule
-------------
A finite-state machine on z_t, vectorized via ``ffill`` of a sparse
±1/0 series:

  - **Long-spread entry** (long A, short β·B):  z_t < -entry_z
  - **Short-spread entry** (short A, long β·B): z_t > +entry_z
  - **Exit** (flat):                              |z_t| < exit_z
                                                  OR stop-loss
                                                  OR max_hold expired

Conflicting events on the same bar (rare; would need ``z < -entry`` and
``|z| < exit`` simultaneously, which is impossible by the threshold
geometry when ``entry > exit``) are resolved by entry-wins.

Why these knobs survive overfitting
-----------------------------------
The literature consensus from Gatev et al. (2006), Do-Faff (2010), and
Vidyamurthy (2004) settles on ``entry_z ≈ 2``, ``exit_z ≈ 0``,
``coint_window ∈ [60, 250]`` trading days. We expose them as
constructor args for ablation but keep the defaults at the consensus
values rather than tuning them to our specific OOS window.

Stop-loss
---------
A pair trade can blow up if the cointegration breaks — i.e. the spread
walks away monotonically rather than reverting. Without a stop, a
single such episode can wipe out years of small profits. We add a
``stop_z`` cap: positions are exited unconditionally when ``|z_t|``
exceeds ``stop_z`` (typical: 3.5-4.0). This is also Vidyamurthy's
recommendation. Setting ``stop_z = 0`` disables the stop.

Max-hold guard
--------------
Pure mean-reversion trades can sit waiting for reversion for arbitrary
durations; the spread *is* statistically guaranteed to revert, but the
distribution of the wait time has a fat right tail. ``max_hold = 0``
disables the time-stop; default is 60 bars (~3 months on daily data)
which is consistent with empirical reversion half-lives of cointegrated
equity-ETF pairs (Schwartz 1997, Lo et al. 2010).

What is intentionally *not* here
--------------------------------
- **Same-bar cointegration test as a gate**. A live filter that only
  trades when ADF on the residual rejects unit-root is appealing in
  theory but the test itself has substantial in-sample bias on short
  windows and tends to admit / reject the same regime in clusters,
  amplifying drawdowns rather than damping them. We instead enforce
  the test *once* per backtest run as an offline check and let the
  rolling β + z-score do the dynamic adaptation.
- **Multiple simultaneous pairs**. This module trades one pair at a
  time. A portfolio version (long-short across N pairs with risk
  budgeting) is a natural follow-up but doubles the testing surface.
- **Intra-day execution**. Daily close-to-close is the granularity of
  the available data (Lean daily zips). High-frequency pair trades
  have their own literature and risk model.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class PairsSignal:
    """Per-bar pair-trading artifacts, all aligned with the input close panel.

    Attributes:
        position: ``Series`` of -1 / 0 / +1, the target sign of the spread
            position at each bar. +1 = long spread (long A, short β·B);
            -1 = short spread (short A, long β·B); 0 = flat.
        hedge_ratio: ``Series`` of the rolling β_{t-1} used to define the
            spread at bar t. NaN for the warm-up window.
        zscore: ``Series`` of the spread z-score actually used to make the
            decision at bar t. NaN for the warm-up window.
        spread: ``Series`` of s_t = log P_A - β_{t-1} · log P_B.
    """

    position: pd.Series
    hedge_ratio: pd.Series
    zscore: pd.Series
    spread: pd.Series


class PairsTradingZScore:
    """Cointegration-spread z-score pair trader.

    Defaults are the literature-consensus values; do not silently retune
    them to fit a particular OOS window. The "asymmetric" knobs
    (``stop_z``, ``max_hold``) are tail-risk controls, not alpha knobs.
    """

    def __init__(
        self,
        coint_window: int = 120,
        z_window: int = 60,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        stop_z: float = 4.0,
        max_hold: int = 60,
        half_life_max: float = 0.0,
    ) -> None:
        """
        Args:
            coint_window: trailing window (bars) used to re-estimate the
                hedge ratio β via OLS on log prices.
            z_window: trailing window for the z-score mean/std of the
                spread. Should be <= coint_window so the mean covers the
                same regime that produced β.
            entry_z: |z| threshold above which a new pair position opens.
            exit_z: |z| threshold below which an open position closes back
                to flat.
            stop_z: |z| threshold above which an open position is force-
                exited even though it has not reverted (cointegration may
                have broken). 0 disables the stop.
            max_hold: maximum bars to hold a single pair trade. 0 disables
                the time-stop.
            half_life_max: cap on the residual's OU half-life (in bars).
                We fit ``eps_t = a + rho · eps_{t-1} + u_t`` on a trailing
                window and compute ``half_life = -log(2) / log(rho)``
                whenever ``0 < rho < 1``; entries are suppressed when
                ``half_life > half_life_max`` (the spread is drifting,
                not reverting). ``0`` disables the gate. Chan (2013) and
                Avellaneda-Lee (2010) recommend roughly 5-30 bars on
                daily data; we default to 0 (off) for backwards
                compatibility but turn it on in the equity-pair
                backtest harness.
        """
        if coint_window < 10:
            raise ValueError(f"coint_window must be >= 10, got {coint_window}")
        if z_window < 5:
            raise ValueError(f"z_window must be >= 5, got {z_window}")
        if z_window > coint_window:
            raise ValueError(f"z_window ({z_window}) must be <= coint_window ({coint_window})")
        if entry_z <= 0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0:
            raise ValueError(f"exit_z must be >= 0, got {exit_z}")
        if exit_z >= entry_z:
            raise ValueError(f"exit_z ({exit_z}) must be strictly less than entry_z ({entry_z})")
        if stop_z < 0:
            raise ValueError(f"stop_z must be >= 0, got {stop_z}")
        if stop_z != 0 and stop_z <= entry_z:
            raise ValueError(f"stop_z ({stop_z}) must exceed entry_z ({entry_z}) when set")
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")
        if half_life_max < 0:
            raise ValueError(f"half_life_max must be >= 0, got {half_life_max}")
        self.coint_window = int(coint_window)
        self.z_window = int(z_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.stop_z = float(stop_z)
        self.max_hold = int(max_hold)
        self.half_life_max = float(half_life_max)
        self.name = (
            f"pairs_z_c{coint_window}_z{z_window}_e{entry_z:g}_x{exit_z:g}_s{stop_z:g}_h{max_hold}"
            + (f"_hl{half_life_max:g}" if half_life_max > 0 else "")
        )

    # ------------------------------------------------------------------ #
    # Internal helpers
    # ------------------------------------------------------------------ #
    @staticmethod
    def _rolling_ols_beta(log_a: pd.Series, log_b: pd.Series, window: int) -> pd.Series:
        """Rolling OLS slope of ``log_a`` on ``log_b`` (no intercept-demean
        trick — we use the standard
        ``β = Cov(A, B) / Var(B)`` formula on the trailing window, which
        is equivalent to OLS with a per-window intercept).

        Returns a Series aligned with the input; NaN until the window fills.
        """
        # Rolling means
        ma = log_a.rolling(window).mean()
        mb = log_b.rolling(window).mean()
        # Rolling Cov(A, B) = E[A·B] - E[A]·E[B]
        eab = (log_a * log_b).rolling(window).mean()
        cov = eab - ma * mb
        # Rolling Var(B) = E[B^2] - E[B]^2
        ebb = (log_b * log_b).rolling(window).mean()
        var_b = ebb - mb * mb
        # Guard against numerical zero variance: returns NaN there.
        beta = cov / var_b.where(var_b > 1e-12, np.nan)
        return beta

    @staticmethod
    def _rolling_half_life(spread: pd.Series, window: int) -> pd.Series:
        """Rolling OU half-life of the spread.

        Fit ``eps_t = a + rho · eps_{t-1} + u_t`` on the trailing ``window`` of
        the spread. Half-life of mean reversion is ``-log(2) / log(rho)``.
        Returns NaN whenever the AR(1) coefficient is non-stationary
        (``rho <= 0`` or ``rho >= 1``) — i.e. the rolling window does not
        actually support a reverting model.
        """
        x = spread.shift(1)
        y = spread
        mx = x.rolling(window).mean()
        my = y.rolling(window).mean()
        cov = (x * y).rolling(window).mean() - mx * my
        var = (x * x).rolling(window).mean() - mx * mx
        rho = cov / var.where(var > 1e-12, np.nan)
        # Only return half-life for genuinely mean-reverting fits.
        with np.errstate(invalid="ignore", divide="ignore"):
            hl = -np.log(2.0) / np.log(rho.where((rho > 0) & (rho < 1), np.nan))
        return hl

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def signals(self, close: pd.DataFrame) -> PairsSignal:
        """Compute pair-trade artifacts from a two-column close panel.

        Args:
            close: DataFrame with exactly two columns (asset A then B) and
                a chronologically sorted DatetimeIndex. NaNs in either leg
                are propagated — no trades are emitted during gaps.

        Returns:
            ``PairsSignal`` with the per-bar position, β, z-score, spread.
        """
        if close.shape[1] != 2:
            raise ValueError(
                f"PairsTradingZScore expects a 2-column close panel, got {close.shape[1]}"
            )
        if not close.index.is_monotonic_increasing:
            raise ValueError("close index must be sorted in ascending time order")
        if len(close) == 0:
            empty = pd.Series(dtype=float, index=close.index)
            return PairsSignal(
                position=empty.astype(float),
                hedge_ratio=empty,
                zscore=empty,
                spread=empty,
            )

        a = close.iloc[:, 0].astype(float)
        b = close.iloc[:, 1].astype(float)

        # log prices — guard against non-positive entries (would give -inf / NaN)
        log_a = np.log(a.where(a > 0))
        log_b = np.log(b.where(b > 0))

        # Rolling hedge ratio; shift(1) so β at bar t reflects info up to t-1.
        beta_raw = self._rolling_ols_beta(log_a, log_b, self.coint_window)
        beta_lag = beta_raw.shift(1)

        # Spread, using the lagged β. log_a[t] and log_b[t] are end-of-day
        # observables; β_{t-1} was fixed last bar. So the *same-bar* spread
        # uses only information known by EOD t.
        spread = log_a - beta_lag * log_b

        # Rolling z-score of spread, shifted so the moments used at bar t
        # exclude bar t itself (strict causality).
        spread_mean = spread.rolling(self.z_window).mean().shift(1)
        spread_std = spread.rolling(self.z_window).std(ddof=0).shift(1)
        spread_std = spread_std.where(spread_std > 1e-12, np.nan)
        z = (spread - spread_mean) / spread_std

        # ------------------------------------------------------------------
        # Half-life regime gate (optional)
        # ------------------------------------------------------------------
        # When ``half_life_max > 0``, we suppress entries on bars where the
        # rolling OU half-life of the spread is undefined (non-stationary
        # fit) or exceeds ``half_life_max``. The half-life used at bar t is
        # computed on info through t-1 (shift(1)) — strictly causal.
        if self.half_life_max > 0:
            hl = self._rolling_half_life(spread, self.z_window).shift(1)
            regime_ok = (hl > 0) & (hl <= self.half_life_max)
            regime_ok = regime_ok.fillna(False)
        else:
            regime_ok = pd.Series(True, index=z.index)

        # ------------------------------------------------------------------
        # Position state machine
        # ------------------------------------------------------------------
        # Events:
        long_entry = ((z < -self.entry_z) & regime_ok).fillna(False)
        short_entry = ((z > self.entry_z) & regime_ok).fillna(False)
        exit_event = (z.abs() < self.exit_z).fillna(False)
        if self.stop_z > 0:
            stop_event = (z.abs() > self.stop_z).fillna(False)
        else:
            stop_event = pd.Series(False, index=z.index)

        # Build sparse target-position events. Order matters: stop ⩾ exit > entry,
        # because a stop should never be overridden by a fresh entry on the same bar.
        events = pd.Series(np.nan, index=z.index, dtype=float)
        events = events.mask(long_entry, 1.0)
        events = events.mask(short_entry, -1.0)
        events = events.mask(exit_event, 0.0)
        events = events.mask(stop_event, 0.0)

        state = events.ffill().fillna(0.0)

        # Max-hold: walk forward once. We can't avoid the loop because the
        # holding clock resets path-dependently on each exit / direction
        # change. O(n) over the bars.
        if self.max_hold > 0:
            arr = state.to_numpy(copy=True)
            held = 0
            prev_sign = 0.0
            for t in range(len(arr)):
                cur = arr[t]
                if cur == 0.0:
                    held = 0
                    prev_sign = 0.0
                    continue
                if cur != prev_sign:
                    # New trade (entry or direction flip)
                    held = 1
                    prev_sign = cur
                else:
                    held += 1
                    if held > self.max_hold:
                        arr[t] = 0.0
                        held = 0
                        prev_sign = 0.0
            state = pd.Series(arr, index=z.index)

        return PairsSignal(
            position=state.astype(float),
            hedge_ratio=beta_lag.astype(float),
            zscore=z.astype(float),
            spread=spread.astype(float),
        )
