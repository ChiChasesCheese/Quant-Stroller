"""Volatility-regime long/flat strategy: own the asset only when it is calm.

Economic thesis
---------------
A long line of empirical work shows that *expected return per unit of risk*
falls when realized volatility rises:

  - **Moreira & Muir (2017), "Volatility-Managed Portfolios" (JF)**: scaling
    factor exposure by ``1/sigma²`` produces large positive alphas across the
    market, SMB, HML, MOM and most international factor portfolios. Their
    central empirical claim: volatility predicts vol but not returns, so
    Sharpe ratios are systematically higher when sigma is low.
  - **Ang, Hodrick, Xing, Zhang (2006)**: stocks with high realized
    idiosyncratic volatility *underperform* — a low-vol anomaly that
    survives a battery of risk-factor controls.
  - **Frazzini & Pedersen (2014), "Betting Against Beta"**: leveraged
    constraints push high-vol assets to lower risk-adjusted returns; the
    long-low-vol / short-high-vol portfolio earns a robust premium.
  - **Cochrane (2011), "Discount Rates" (JF presidential address)**: most
    of the variation in expected returns is *time-varying* — i.e., regime,
    not cross-section. The clearest regime signal is volatility itself.

The mechanism applies as cleanly to a single asset as to a panel: the same
asset has higher Sharpe in calm regimes than in volatile ones. A binary
long-when-calm / flat-when-volatile rule turns that into a tradable signal.

Why this is a complement, not a substitute, to what's already shipped
---------------------------------------------------------------------
The repository currently has trend (sma_crossover, trend_following), dual
momentum (dual_momentum, dual_momentum_v2), cross-sectional momentum
(cs_momentum, topk_momentum_rp, momentum_tilted_rp), risk-parity allocators
(risk_parity, universal_rp), a regime+vol-target *wrapper* (regime.py) and
a mean-reversion strategy (bb_reversion). None is a *standalone* binary
strategy that times exposure off realized volatility — the closest piece,
``apply_vol_target`` in ``regime.py``, is a continuous overlay that requires
a host strategy's weights. ``VolRegimeLong`` is a first-class ``Strategy``:
it takes a single asset's bars and produces entry/exit events.

Mechanically distinct from the trend and MR strategies in the repo:

  * **Trend / momentum** (sma_crossover, trend_following, dual_momentum):
    direction-based — fire when price clears a moving threshold. Insensitive
    to volatility *per se*. Whipsaw badly in choppy bear markets.
  * **Bollinger mean reversion** (bb_reversion): fire on price extremes
    relative to recent stdev. Volatility enters only as a normalizer for
    the price-band test; the band breach drives the entry.
  * **Vol regime** (this file): fires purely on the *level* of realized
    volatility, independent of price direction. Picks up the
    Moreira-Muir/Frazzini-Pedersen regime — risk-on when sigma is low, flat
    otherwise. Expected to be *positively* correlated with calm-regime
    buy-and-hold and *near-zero* correlated with trend strategies in
    panicky-but-trending regimes (e.g. 2020-March, 2022-Q1) — exactly the
    diversification profile the project is missing.

Signal construction
-------------------
Causal indicators (all rolling, all backward-looking):

  sigma_t        = annualized stdev of log returns over ``vol_window`` bars
  band_lo_t  = rolling ``low_pct``-th percentile of sigma over ``calib_window``
  band_hi_t  = rolling ``high_pct``-th percentile of sigma over ``calib_window``

State machine with hysteresis (``low_pct < high_pct``):

  if sigma_{t-1} ≤ band_lo_{t-1}: state[t] = LONG  (calm regime confirmed)
  if sigma_{t-1} ≥ band_hi_{t-1}: state[t] = FLAT  (volatile regime confirmed)
  otherwise:                  state[t] = state[t-1]  (carry previous)

Hysteresis is critical: a single percentile threshold would flip-flop the
position any time sigma crossed it. Using two bands creates a "dead zone" where
position is sticky — substantially fewer trades and lower turnover cost.

Why percentile thresholds, not absolute (e.g., "20% annualized")
----------------------------------------------------------------
Absolute thresholds embed a market-specific prior. SPY trades around 15%
annualized vol; EUR/USD around 8%; BTC around 50%. A single "20%" rule
would be a buy-and-hold for FX and a permanent-flat for crypto. The
rolling-percentile formulation auto-adapts to each asset's vol distribution
without per-symbol tuning. The trade-off is that we lose the ability to
say "stay flat above 30% no matter what" — a tail-risk floor — which we
handle by capping ``high_pct`` to a quantile (e.g. 80) that historically
maps to crisis vol levels.

The ``shift(1)`` on sigma and on the bands is mandatory: sigma_t is computed from
returns through bar t, which includes today's close. Using sigma_{t-1} ensures
the decision at bar t depends only on information available *before* the
close at t — strictly causal.

What is intentionally *not* here
--------------------------------
- Continuous position sizing (``size = target_vol / sigma``). The ``Strategy``
  ABC is binary by contract. The continuous sizing is what
  ``regime.apply_vol_target`` already provides as a *wrapper*; this is the
  binary primitive.
- A trend filter (``close > SMA200``). Adding one would double the strategy
  with ``trend_following``; the contribution we want here is the
  *uncorrelated* vol-regime signal, not a re-skinned MA crossover.
- Short selling. The economic case for shorting high-vol regimes is much
  weaker than for staying flat — risk-aversion-driven flows can squeeze
  shorts even when fundamentals deteriorate. Asymmetric: long when calm,
  flat otherwise. Single binary state.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class VolRegimeLong(Strategy):
    """Long when realized volatility is in its calm regime; flat otherwise."""

    def __init__(
        self,
        vol_window: int = 21,
        calib_window: int = 252,
        low_pct: float = 50.0,
        high_pct: float = 80.0,
        periods_per_year: int = 252,
    ) -> None:
        """
        Args:
            vol_window: rolling window (in bars) for realized stdev of log
                returns. 21 ≈ one trading month on daily bars — standard.
            calib_window: rolling window for the percentile thresholds. 252
                ≈ one trading year — long enough to span a vol regime cycle
                without baking in the most recent few weeks.
            low_pct: lower percentile (entry threshold). sigma ≤ this percentile
                of its trailing distribution → enter long.
            high_pct: upper percentile (exit threshold). sigma ≥ this percentile
                → exit to flat. Must be > low_pct (strict) for hysteresis.
            periods_per_year: annualization factor for sigma. 252 for daily
                equity / FX, 365 for daily crypto. Pure scaling — does not
                affect the *percentile* comparison, only the sigma value
                reported on the factor.
        """
        if vol_window < 2:
            raise ValueError(f"vol_window must be >= 2, got {vol_window}")
        if calib_window < vol_window:
            raise ValueError(f"calib_window ({calib_window}) must be >= vol_window ({vol_window})")
        if not 0.0 < low_pct < high_pct < 100.0:
            raise ValueError(f"need 0 < low_pct ({low_pct}) < high_pct ({high_pct}) < 100")
        if periods_per_year < 1:
            raise ValueError(f"periods_per_year must be >= 1, got {periods_per_year}")
        self.vol_window = int(vol_window)
        self.calib_window = int(calib_window)
        self.low_pct = float(low_pct)
        self.high_pct = float(high_pct)
        self.periods_per_year = int(periods_per_year)
        self.name = f"vol_regime_v{vol_window}_c{calib_window}_lo{low_pct:g}_hi{high_pct:g}"

    def signals(self, bars: pd.DataFrame) -> Signal:
        close = bars["close"].astype(float).reset_index(drop=True)

        # ---- Realized volatility on log returns (causal up to bar t) ----
        # np.log of a non-positive close would warn; guard by replacing
        # non-positive with NaN. Real price series should never have these,
        # but defensive against synthetic test data.
        safe_close = close.where(close > 0, other=np.nan)
        logret = np.log(safe_close / safe_close.shift(1))
        sigma = logret.rolling(self.vol_window).std(ddof=0) * np.sqrt(self.periods_per_year)

        # Causal shift: today's decision uses yesterday-and-earlier sigma only.
        sigma_lag = sigma.shift(1)

        # ---- Rolling percentile bands ----
        # ``Rolling.quantile`` is causal by construction (uses bars
        # t-calib_window+1 .. t). Then shift(1) so today's threshold is
        # built from data strictly before today.
        band_lo = (
            sigma.rolling(self.calib_window, min_periods=self.calib_window)
            .quantile(self.low_pct / 100.0)
            .shift(1)
        )
        band_hi = (
            sigma.rolling(self.calib_window, min_periods=self.calib_window)
            .quantile(self.high_pct / 100.0)
            .shift(1)
        )

        # ---- State machine: long when sigma confirms calm, flat when volatile,
        # hold previous otherwise. Vectorize with a sparse-event ffill. ----
        # Events: enter (sigma ≤ low band), exit (sigma ≥ high band). Where both
        # would fire on the same bar (impossible by band ordering, but be
        # safe): exit wins (defensive — protects against synthetic test
        # data where bands could degenerate).
        enter_event = (sigma_lag <= band_lo).fillna(False)
        exit_event = (sigma_lag >= band_hi).fillna(False)

        state_events = pd.Series(np.nan, index=close.index, dtype=float)
        state_events = state_events.mask(enter_event, 1.0)
        state_events = state_events.mask(exit_event, 0.0)  # exit overrides enter
        state = state_events.ffill().fillna(0.0)

        # ---- Convert state to entry/exit booleans ----
        # An "entry" fires on the bar where state flips 0→1; an "exit" on
        # the bar where state flips 1→0. The VBT engine consumes these as
        # the boolean event series for ``Portfolio.from_signals``.
        prev = state.shift(1, fill_value=0.0)
        entries = (state >= 0.5) & (prev < 0.5)
        exits = (state < 0.5) & (prev >= 0.5)

        return Signal(
            long_entries=entries.astype(bool).reset_index(drop=True),
            long_exits=exits.astype(bool).reset_index(drop=True),
        )
