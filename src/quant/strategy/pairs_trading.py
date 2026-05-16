"""Cointegration-based pairs trading on a log-spread z-score.

Economic thesis
---------------
Two assets are *cointegrated* if there exists a fixed linear combination of
their log prices that is stationary even when each individual log price is
not. The canonical references are Engle-Granger (1987) on the formal
definition and test, Vidyamurthy (2004) on industry-grade implementation,
and Gatev-Goetzmann-Rouwenhorst (2006) on the historical equity-pair
record (~6-11 % annualized for 1962-2002 on US equities before transaction
costs ate ~1/3 of it).

The intuition is mechanical: if two assets share a long-run economic
relationship (broad-market vs sector ETF, two share classes of the same
issuer, two oil majors that hedge each other's idiosyncratic moves), then
short-horizon dislocations between them — driven by liquidity shocks,
order-flow imbalances, or single-name news that doesn't carry over —
tend to revert. Trading the *spread* rather than each asset isolates that
relative-value signal from the market-direction noise that dominates
single-asset returns.

Why this is a complement to everything already in the repo
----------------------------------------------------------
Every existing strategy has *directional* exposure: cross-sectional
momentum tilts toward winners, dual momentum sits in cash or in the
winning sleeve, trend-following rides breakouts, BBReversion is long-only
mean-reversion. All of them are positively correlated with the market they
trade. A dollar-neutral pair has, by construction, near-zero beta to that
market — so it picks up where the procyclical lineup runs out of
diversification.

Signal construction
-------------------
For a price panel with two columns (asset A and asset B):

  1. Rolling OLS of ``log(A)`` on ``log(B)`` over a window of ``window``
     bars. The slope is the hedge ratio ``b_t``; the intercept is ``a_t``.
     Both are estimated from data through bar ``t`` then ``shift(1)``-ed,
     so ``b`` and ``a`` used at bar ``t`` are based only on data through
     ``t-1``. (We need closed-form rolling regression because pandas has
     no built-in for this — we use the standard means/variances identity:
     ``beta = cov(x,y) / var(x)`` where ``x = log(B)``, ``y = log(A)``.)

  2. Residual spread:
     ``s_t = log(A_t) - b_{t-1} * log(B_t) - a_{t-1}``.

  3. Rolling mean and stdev of the spread, both with a window of
     ``window`` bars and both also ``shift(1)``-ed. The current spread
     ``s_t`` is compared against these to form the z-score
     ``z_t = (s_t - mu_{t-1}) / sigma_{t-1}``.

Trade rules
-----------
Define the *pair state* ``q_t in {-1, 0, +1}``:

  - ``q_t = +1`` (long pair): we expect ``A`` to outperform ``B``. Hold
    ``+1`` of A and ``-b_{t-1}`` of B in log-price units (or, in dollar
    terms, equal notional on each leg). Triggered when
    ``z_t < -entry_z`` (the spread is unusually negative).

  - ``q_t = -1`` (short pair): opposite. Triggered when
    ``z_t > +entry_z``.

  - ``q_t = 0`` (flat): triggered when ``|z_t| < exit_z`` after a
    non-zero state, or when ``|z_t| > stop_z`` (regime-break stop).

Time stop
---------
Pure z-score reversion can sit in a slow-bleed position for weeks if the
spread keeps drifting against the mean. We add an optional hard
``max_hold`` exit: positions older than ``max_hold`` bars are flushed
regardless of the z-score state. Set ``max_hold = 0`` to disable. This
is the same discipline ``bb_reversion.py`` uses on single-asset mean
reversion and substantially reduces tail risk on regime breaks (the
typical failure mode of pairs: one of the two names re-rates due to
fundamentals, the spread doesn't revert).

Dollar-neutral weights
----------------------
``target_weights(close)`` returns a two-column DataFrame of *signed*
weights with rows that sum to **zero**, not one — this strategy is
dollar-neutral. The portfolio engine in this repository is long-only,
so for backtesting we provide a custom harness in
``research/pairs_trading_backtest.py`` that handles long-short PnL.
Tests verify the signal contract directly.

Causality
---------
All rolling stats are ``.shift(1)``-ed before they participate in
``z_t`` or in the state. A truncation test (``test_pairs_trading.py``)
asserts that signals on the first ``N`` bars are bit-identical whether
the input is truncated at ``N`` or extends to ``2N``.

What is intentionally not here
------------------------------
- ADF / Johansen cointegration *test* gating. The full Engle-Granger
  procedure includes a unit-root test on the residual; we'd then
  refuse to trade pairs whose p-value > 0.05 over the last lookback.
  This is omitted from the strategy *class* on purpose: the test is
  expensive (statsmodels invokes regression for each rolling window)
  and contributes negligibly when the user has already curated pairs
  by economic logic (SPY-vs-QQQ, sector pair, share-class pair). The
  ``research/`` script runs the test offline to *select* pairs, but
  the live signal does not re-test inside the rolling loop.

- Half-life-based position sizing. AQR-style implementations size each
  trade inversely to the spread's OU half-life; we keep flat unit size
  to make the implementation transparent and the parameter footprint
  small. Tune externally with ``apply_vol_target`` from ``regime.py``.

- Asymmetric entry/exit thresholds. Symmetric in z; if one side has a
  structural drift, the right answer is to model that drift (the
  Engle-Granger residual already removes a linear trend), not to
  asymmetrize thresholds.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class PairsTrading(PortfolioStrategy):
    """Cointegration-based pairs trading on the log-spread z-score.

    Emits *signed* dollar-neutral weights (``+w, -w``) for the two-column
    close panel. This deliberately violates the long-only convention of
    ``PortfolioStrategy`` because the diversifying alpha here is in the
    spread, not the direction. Use ``research/pairs_trading_backtest.py``
    for end-to-end PnL; ``PortfolioEngine`` will clip the shorts.
    """

    name = "pairs_trading"

    def __init__(
        self,
        window: int = 60,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        stop_z: float = 4.0,
        max_hold: int = 30,
        leg_weight: float = 0.5,
    ) -> None:
        """
        Args:
            window: rolling window (bars) for OLS hedge-ratio estimation
                AND for the spread's mean/stdev. Connors-style intraday
                pairs use 20-40 bars; daily equity pairs are usually
                40-120. Default 60 is the equity-research median.
            entry_z: |z| threshold to open a position. Higher = fewer,
                more extreme entries. Gatev et al. used 2.0 (the
                "two-standard-deviation" rule); Avellaneda-Lee 2010
                showed 1.0-1.5 also works on equities with shorter
                lookbacks. Default 2.0.
            exit_z: |z| threshold to *close* an open position
                (reversion completed). Must satisfy
                ``0 <= exit_z < entry_z``.
            stop_z: |z| threshold for a regime-break stop-out
                (the spread blew through the entry level instead of
                reverting). Must satisfy ``stop_z > entry_z``.
            max_hold: maximum bars a position may be held before
                forced exit. ``0`` disables the time stop. Industry
                practice on daily data is 20-40.
            leg_weight: notional fraction per leg. 0.5 means 50 %
                gross on each side (1.0 total gross exposure). The
                strategy is dollar-neutral so the *net* exposure is
                zero regardless.
        """
        if window < 5:
            raise ValueError(f"window must be >= 5, got {window}")
        if entry_z <= 0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0 or exit_z >= entry_z:
            raise ValueError(
                f"exit_z must satisfy 0 <= exit_z < entry_z; got exit_z={exit_z}, entry_z={entry_z}"
            )
        if stop_z <= entry_z:
            raise ValueError(f"stop_z must be > entry_z; got stop_z={stop_z}, entry_z={entry_z}")
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")
        if not 0 < leg_weight <= 1.0:
            raise ValueError(f"leg_weight must be in (0, 1], got {leg_weight}")

        self.window = int(window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.stop_z = float(stop_z)
        self.max_hold = int(max_hold)
        self.leg_weight = float(leg_weight)
        self.name = f"pairs_w{window}_e{entry_z:g}_x{exit_z:g}_s{stop_z:g}_h{max_hold}"

    def spread(self, close: pd.DataFrame) -> pd.DataFrame:
        """Compute rolling-regression diagnostics for the two-column pair.

        Returns a DataFrame with columns ``[beta, alpha, spread, mu, sigma, z]``
        all aligned with ``close``. Every column is causally shifted: the
        value at bar ``t`` uses only data through ``t-1`` (and ``close_t``
        itself for ``spread_t``).
        """
        if close.shape[1] != 2:
            raise ValueError(f"PairsTrading needs exactly 2 columns (A, B); got {close.shape[1]}")
        a_col, b_col = close.columns[0], close.columns[1]
        a = close[a_col].astype(float)
        b = close[b_col].astype(float)
        # Log prices. We work in logs so β is a pure return-ratio and
        # equal-notional dollar legs implement the hedge directly.
        x = np.log(b.replace(0, np.nan))
        y = np.log(a.replace(0, np.nan))

        # Rolling OLS: b = cov(x,y) / var(x); a = mean(y) - b * mean(x).
        # min_periods=window enforces strict warm-up (no estimates from
        # an under-filled window).
        w = self.window
        mx = x.rolling(w, min_periods=w).mean()
        my = y.rolling(w, min_periods=w).mean()
        vx = x.rolling(w, min_periods=w).var(ddof=0)
        cxy = (x * y).rolling(w, min_periods=w).mean() - mx * my
        beta_now = cxy / vx.replace(0, np.nan)
        alpha_now = my - beta_now * mx

        # Causal shift: parameters used at bar t are estimated from bars
        # [t-w, t-1]. Combined with mu/sigma below, every quantity at t
        # is strictly based on data through t-1 except the raw close[t]
        # that defines the *current* spread observation.
        beta = beta_now.shift(1)
        alpha = alpha_now.shift(1)

        spread = y - beta * x - alpha  # uses close[t] and shifted params

        # Rolling stats of the spread, also strictly causal. We use the
        # *current* spread series for mu/sigma — wait, that would use
        # spread[t] inside mu[t]'s window. We rebase: rolling stats of
        # spread are .shift(1)-ed too, so mu[t] / sigma[t] use spread
        # through t-1.
        mu_raw = spread.rolling(w, min_periods=w).mean()
        sigma_raw = spread.rolling(w, min_periods=w).std(ddof=0)
        mu = mu_raw.shift(1)
        sigma = sigma_raw.shift(1)

        z = (spread - mu) / sigma.replace(0, np.nan)

        return pd.DataFrame(
            {
                "beta": beta,
                "alpha": alpha,
                "spread": spread,
                "mu": mu,
                "sigma": sigma,
                "z": z,
            },
            index=close.index,
        )

    def _state_machine(self, z: pd.Series) -> pd.Series:
        """Vectorize the z-score → pair-state transitions then apply the
        path-dependent ``max_hold`` clock in a single O(n) walk.

        Returns a Series with values in ``{-1, 0, +1}`` aligned to ``z``.
        """
        n = len(z)
        z_arr = z.to_numpy()
        state = np.zeros(n, dtype=np.int8)
        cur = 0  # current pair state
        held = 0
        for t in range(n):
            zt = z_arr[t]
            if np.isnan(zt):
                state[t] = cur
                continue

            # Stop-out first: takes priority over everything except
            # being already-flat (no risk to flush).
            if cur != 0 and abs(zt) > self.stop_z:
                cur = 0
                held = 0
                state[t] = cur
                continue

            # Exit second: spread reverted past the inner band.
            if cur != 0 and abs(zt) < self.exit_z:
                cur = 0
                held = 0
                state[t] = cur
                continue

            # Max-hold third: not a price signal, a time stop.
            if cur != 0 and self.max_hold > 0 and held >= self.max_hold:
                cur = 0
                held = 0
                state[t] = cur
                continue

            # Entry: only when currently flat.
            if cur == 0:
                if zt > self.entry_z:
                    # Spread too high → expect A to revert down vs B.
                    # Short A, long B → pair state = -1.
                    cur = -1
                    held = 1
                elif zt < -self.entry_z:
                    cur = +1
                    held = 1
            else:
                held += 1
            state[t] = cur
        return pd.Series(state.astype(float), index=z.index)

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        """Signed two-column weights. Row sum is zero (dollar-neutral).

        Sign convention (matching ``_state_machine``):

          - state = +1  →  +leg_weight on A, -leg_weight on B
          - state = -1  →  -leg_weight on A, +leg_weight on B
          - state =  0  →  0, 0

        Note that this deliberately violates the ``PortfolioStrategy``
        long-only convention; see class docstring.
        """
        diag = self.spread(close)
        state = self._state_machine(diag["z"])

        a_col, b_col = close.columns[0], close.columns[1]
        w = pd.DataFrame(0.0, index=close.index, columns=[a_col, b_col])
        w[a_col] = state * self.leg_weight
        w[b_col] = -state * self.leg_weight
        return w
