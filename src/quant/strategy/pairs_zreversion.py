"""Pairs / cointegration mean-reversion strategy.

Economic thesis
---------------
Two assets ``A`` and ``B`` whose log-prices share a common long-run
trend ("cointegrate") have a residual spread

    z_t = log P_A,t  -  β · log P_B,t  -  alpha

that is stationary even though ``log P_A`` and ``log P_B`` are
individually random-walks. When the spread wanders far from its mean,
trading "long the spread" (long ``A``, short ``β`` units of ``B``) when
``z`` is sufficiently negative — and the mirror trade when ``z`` is
sufficiently positive — earns the reversion as the residual snaps back
to its long-run mean.

References:

  - Engle & Granger (1987), "Co-Integration and Error Correction:
    Representation, Estimation, and Testing." The original cointegration
    framework.
  - Gatev, Goetzmann & Rouwenhorst (2006), "Pairs Trading: Performance
    of a Relative-Value Arbitrage Rule." A 50-year empirical study
    showing pairs trading earned a Sharpe of ~1 net of costs on US
    equities, with the alpha decaying — but not vanishing — after the
    publication.
  - Avellaneda & Lee (2010), "Statistical Arbitrage in the U.S. Equities
    Market." The PCA-residual generalization that powers most modern
    quant funds.
  - Vidyamurthy (2004), "Pairs Trading: Quantitative Methods and
    Analysis." A practitioner's reference for hedge-ratio choice.

Why this complements the existing 12 strategies
-----------------------------------------------
Every strategy currently in the repo is *directional* (buy when up,
sell when down, or rotate to whatever is up the most). Even
``bb_reversion`` is directional with a long-only, trend-conditioned
mean-reversion overlay. None of them is a *spread* strategy: a strict
long-A-short-B (or short-A-long-B) trade whose P/L depends only on
``A`` vs ``B`` relative motion, not on either's absolute return.

Mechanically this means the strategy's equity-curve return correlation
with every existing strategy on the same single-asset universe is near
zero — making it a strong diversification candidate on Criterion 2 of
the acceptance bar even before any single-asset Sharpe argument.

Signal construction
-------------------
Inputs:

  - ``bars`` is a single-asset bars frame whose ``close`` is treated as
    the *spread series* — typically ``exp(log P_A - β · log P_B)`` so
    the synthetic instrument's log-returns equal the long-A / short-βB
    pair P/L. The strategy is engine- and constructor-agnostic.

Indicators (all rolling, all causal — ``shift(1)`` so today's close is
not in its own window):

  - log-spread:    ``s_t = log close_t``
  - rolling mean:  ``μ_t = SMA_w(s)_{t-1}``
  - rolling stdev: ``sigma_t = STD_w(s)_{t-1}``
  - z-score:       ``z_t = (s_t - μ_t) / sigma_t``

Entry / exit *events*:

  - long-spread entry:  ``z_t < -entry_z``  AND  ``z_{t-1} ≥ -entry_z``
  - long-spread exit:   ``z_t ≥ -exit_z``   OR   stop-loss   OR   max-hold
  - short-spread entry: ``z_t > +entry_z``  AND  ``z_{t-1} ≤ +entry_z``
  - short-spread exit:  ``z_t ≤ +exit_z``   OR   stop-loss   OR   max-hold

Stop-loss and max-hold guards
-----------------------------
A pair can structurally *break* — the cointegration relationship that
made the residual stationary may stop holding (an oil pipeline change,
a central bank intervention, a corporate event for an equity pair).
When that happens a pure-z-score system bleeds, holding losers as the
spread keeps widening. We add two guards:

  - ``stop_z``: hard stop-loss when ``|z|`` exceeds this (default 4.0).
    Above ~4sigma either the spread truly broke or the variance estimate
    was severely under-stating tails — either way, the trade is not
    going to work.
  - ``max_hold``: time stop, identical in spirit to the one in
    ``bb_reversion``. Prevents slow-bleed positions if the mean drifts
    after entry.

State machine
-------------
A vectorized scan converts the four event series into a tri-state
position ∈ {-1, 0, +1}. Conflict resolution: simultaneous opposite
events (e.g., a long-entry and short-entry on the same bar — which can
happen only if the z-score crosses through both bands intra-bar) is
resolved in favour of *flat*: paths that erratic are not
mean-reverting in the way this strategy assumes.

What is intentionally *not* here
--------------------------------
- Pair-formation. Choice of ``A``, ``B``, and the rolling-``β`` method
  is the caller's. ``quant.alpha.pairs.RollingHedgeRatio`` provides a
  convenient default but the strategy is agnostic.
- Position-sizing by volatility / Kelly. Strategy ABC is integer-state;
  vol-target wrappers belong in the portfolio layer.
- Half-life / ADF gating of the spread. Important for production but
  is a separate orthogonal filter; we expose ``min_z_window`` as a
  proxy and leave deeper diagnostics to the research layer.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class PairsZReversion(Strategy):
    """Z-score band reversion on a synthetic spread series.

    The Strategy ABC's contract is a single bars frame in, Signal out,
    so the *spread* is encoded as the ``close`` column of bars. The
    research / live layer is responsible for constructing the synthetic
    spread (typically ``exp(log P_A - β log P_B)``) before invoking
    :meth:`signals`.
    """

    def __init__(
        self,
        z_window: int = 60,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        stop_z: float = 4.0,
        max_hold: int = 20,
        ar1_filter: float | None = None,
        ar1_window: int = 120,
    ) -> None:
        """
        Args:
            z_window: rolling window for spread mean / stdev. Should be
                long enough to estimate the spread distribution but short
                enough to track regime drift. 40-120 bars is the literature
                sweet spot on daily data.
            entry_z: |z| threshold to *enter* a position. 1.5-2.5 are
                typical. Lower means more trades, smaller per-trade edge,
                higher cost drag. Higher means fewer, fatter trades.
            exit_z: |z| threshold to *exit*. Must satisfy
                ``0 <= exit_z < entry_z``. Setting ``exit_z = 0`` is the
                pure mean-touch exit; ``exit_z > 0`` lets the spread
                drift back toward but not all the way to the mean,
                which empirically improves hit rate on noisier pairs.
            stop_z: hard stop-loss on ``|z|`` exceeding this. Should be
                ``> entry_z``. Default ``4.0`` is the 99.99th percentile
                of a Gaussian; setting too low truncates good trades,
                too high lets a structurally broken pair bleed.
            max_hold: maximum bars in a position. ``0`` disables the
                time stop. The reversion-or-flush philosophy of
                Connors-style implementations applied to spreads.
            ar1_filter: optional cointegration-quality gate. Estimate
                the rolling lag-1 autocorrelation of spread differences;
                only allow new entries when it is **at most** this value.
                A genuinely mean-reverting OU-residual has a *negative*
                lag-1 AR(1), so values like ``-0.05`` skip stretches
                where the spread is itself a random walk or trending
                (Avellaneda & Lee 2010; Chan 2013, ch. 2). ``None`` (the
                default) disables the filter — preserves the strict
                Engle-Granger / Gatev formulation as the baseline.
            ar1_window: rolling window for the AR(1) estimate. Ignored
                when ``ar1_filter`` is None. Should be at least
                ``z_window`` for stability.
        """
        if z_window < 5:
            raise ValueError(f"z_window must be >= 5, got {z_window}")
        if entry_z <= 0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0:
            raise ValueError(f"exit_z must be >= 0, got {exit_z}")
        if exit_z >= entry_z:
            raise ValueError(f"exit_z must be < entry_z; got exit={exit_z}, entry={entry_z}")
        if stop_z <= entry_z:
            raise ValueError(f"stop_z must be > entry_z; got stop={stop_z}, entry={entry_z}")
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")
        if ar1_filter is not None and (ar1_filter < -1.0 or ar1_filter > 1.0):
            raise ValueError(f"ar1_filter must be in [-1, 1], got {ar1_filter}")
        if ar1_window < 10:
            raise ValueError(f"ar1_window must be >= 10, got {ar1_window}")

        self.z_window = int(z_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.stop_z = float(stop_z)
        self.max_hold = int(max_hold)
        self.ar1_filter = float(ar1_filter) if ar1_filter is not None else None
        self.ar1_window = int(ar1_window)
        ar1_tag = f"_ar{ar1_filter:g}" if ar1_filter is not None else ""
        self.name = (
            f"pairs_zrev_w{z_window}_e{entry_z:g}_x{exit_z:g}_s{stop_z:g}_h{max_hold}{ar1_tag}"
        )

    def signals(self, bars: pd.DataFrame) -> Signal:
        close = bars["close"].astype(float).reset_index(drop=True)
        n = len(close)

        # Use log spread so distance from mean has a natural sigma scale.
        # Log of a non-positive close is undefined; we guard that explicitly.
        with np.errstate(divide="ignore", invalid="ignore"):
            spread = np.log(close.where(close > 0))

        # Rolling moments, causally shifted: μ_t and sigma_t use only data
        # through bar t-1.
        mu = spread.rolling(self.z_window).mean().shift(1)
        sd = spread.rolling(self.z_window).std(ddof=0).shift(1)
        sd_safe = sd.where(sd > 0, np.nan)
        z = ((spread - mu) / sd_safe).astype(float)

        # ---- Event series (booleans) --------------------------------------
        # Crossings, not raw inequalities, so we trigger on the bar the
        # threshold is breached rather than every bar it stays breached.
        z_prev = z.shift(1)
        long_entry = (z < -self.entry_z) & (z_prev >= -self.entry_z)
        short_entry = (z > self.entry_z) & (z_prev <= self.entry_z)

        # ---- Quality gate: rolling lag-1 autocorrelation of Delta(spread).
        # A truly mean-reverting OU-residual has *negative* lag-1 AR(1).
        # If the rolling estimate (causally shifted) sits above the
        # threshold, the residual is itself momentum-y / random-walk —
        # and a band-reversion entry would be fading nothing. This is
        # the practical analogue of Avellaneda-Lee's ADF / half-life
        # gate, expressible without statsmodels. ``None`` skips it.
        if self.ar1_filter is not None:
            d_spread = spread.diff()
            d_lag = d_spread.shift(1)
            # rolling Pearson corr between Delta(spread) and Delta(spread)_{-1}
            # over ar1_window bars, then shift(1) so today's gate uses
            # only data through bar t-1.
            ar1 = d_spread.rolling(self.ar1_window).corr(d_lag).shift(1)
            quality_ok = (ar1 <= self.ar1_filter).fillna(False)
            long_entry = long_entry & quality_ok
            short_entry = short_entry & quality_ok

        # Reversion-side exits: spread came back inside ±exit_z
        long_revert = z >= -self.exit_z
        short_revert = z <= self.exit_z
        # Stop-loss: spread blew past the band — the pair is structurally
        # broken (or the variance estimate is wildly under-stated).
        stop = z.abs() >= self.stop_z

        # NaN-safety: any of these can be NaN before the rolling window
        # has filled. Treat NaN as "no event."
        long_entry = long_entry.fillna(False).astype(bool)
        short_entry = short_entry.fillna(False).astype(bool)
        long_revert = long_revert.fillna(False).astype(bool)
        short_revert = short_revert.fillna(False).astype(bool)
        stop = stop.fillna(False).astype(bool)

        # ---- State machine -----------------------------------------------
        # Tri-state walk-forward: state ∈ {-1 (short spread), 0 (flat),
        # +1 (long spread)}. The loop is O(n); the rolling stats above
        # are vectorized so total cost is dominated by the rolling.
        state = np.zeros(n, dtype=np.int8)
        cur = 0
        held = 0
        le = long_entry.to_numpy()
        se = short_entry.to_numpy()
        lr = long_revert.to_numpy()
        sr = short_revert.to_numpy()
        st = stop.to_numpy()
        max_h = self.max_hold

        for t in range(n):
            if cur == 0:
                # Flat. Two simultaneous opposite entries → stay flat.
                if le[t] and se[t]:
                    cur = 0
                elif le[t]:
                    cur = 1
                    held = 1
                elif se[t]:
                    cur = -1
                    held = 1
            elif cur == 1:
                held += 1
                if st[t] or lr[t] or (max_h > 0 and held > max_h):
                    cur = 0
                    held = 0
            else:  # cur == -1
                held += 1
                if st[t] or sr[t] or (max_h > 0 and held > max_h):
                    cur = 0
                    held = 0
            state[t] = cur

        state_s = pd.Series(state, dtype=int)
        prev = state_s.shift(1, fill_value=0)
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
