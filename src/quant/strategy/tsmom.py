"""Time-series momentum (TSMOM) with per-asset inverse-vol sizing.

Economic thesis
---------------
Moskowitz, Ooi & Pedersen (2012) — *Time Series Momentum* — document a
robust, ~century-spanning anomaly across 58 liquid instruments: the sign
of an asset's trailing 12-month excess return predicts the sign of its
next-month return, **conditional only on the asset's own history** (i.e.,
no cross-sectional ranking). Holding every asset whose past return is
positive, sized to a common volatility target, has produced a Sharpe
near 1.0 net of trading costs across asset classes and decades, and —
critically — earns most of its return during left-tail equity months
(the "crisis-alpha" property AQR markets to pension funds).

Why this is meaningfully different from what the repo already ships
-------------------------------------------------------------------
Existing momentum-ish strategies all fall into one of two buckets:

  - **Event / breakout** (``sma_crossover``, ``trend_following`` Donchian):
    the entry trigger is a *discrete* event (close > N-day high, fast MA
    crosses slow). These wait for the move to confirm itself; whipsaw
    when ranges contract.
  - **Cross-sectional rank** (``cs_momentum``, ``topk_momentum_rp``,
    ``dual_momentum`` / ``v2``, ``momentum_tilted_rp``): pick the top-K
    *relative* winners; every asset competes against every other.

TSMOM is in a third bucket: **per-asset sign**, no breakout event, no
ranking. Each currency / commodity / index is judged on its *own* trailing
return; if positive, take a long position; if not, sit out. Pairwise
correlation with Donchian and CSMomentum is usually 0.4-0.6 — high enough
to be in the same factor family, low enough that an investor wanting a
clean trend bucket usually owns both.

The other genuinely distinctive piece is **per-asset inverse-vol sizing**:
each long contributes the same expected risk to the book. In a basket
where some legs are 3x the vol of others (e.g. AUD vs CHF, BTC vs SPY),
equal-weighting silently concentrates risk in the volatile legs; this
strategy explicitly does not.

Signal construction
-------------------
At each bar ``t`` for asset ``i``:

  1.  ``r_lookback_i,t = close_i,t / close_i,t-L - 1``  (trailing-L return)
  2.  ``sig_i,t = 1 if r_lookback_i,t > 0 else 0``      (long-only sign)
  3.  ``vol_i,t = stdev(daily_ret_i)_t over V days``    (rolling realized vol)
  4.  ``raw_w_i,t = sig_i,t * (vol_target / vol_i,t)``  (inverse-vol sized)
  5.  Cap aggregate gross exposure: if sum of raw_w_i,t > 1, scale all
      weights by 1 / sum (long-only, no leverage).
  6.  Apply holding-period gating: rebalance only every ``H`` bars; on
      non-rebalance bars carry forward the last decision.

The shift discipline is enforced by ``PortfolioEngine`` (which lags
weights by one bar at execution); the *features* themselves (``pct_change``,
``rolling``) are strictly backward-looking, so the combined two-step
lag is causal. See the ``test_tsmom_no_lookahead`` test for the proof:
truncating the panel to t+k does not change ``w[t]`` for any t.

Defaults
--------
- ``lookback = 126`` (~6 months): Moskowitz-Ooi-Pedersen's headline is
  252d, but for FX and crypto a 126d window keeps the strategy responsive
  to regime flips that hit currencies harder than equity indices.
- ``vol_window = 60`` (~3 months): standard AQR scaling window. Long
  enough to suppress idiosyncratic vol shocks, short enough that the
  estimate adapts inside a year.
- ``vol_target_per_asset = 0.10``: each long aims for 10% annualized
  vol contribution. With ≤6 majors in the FX basket that puts the
  fully-invested book around 25-40% annualized vol pre-correlation, in
  the institutional carry/trend zone.
- ``holding_period = 21`` (monthly rebalance): turnover ~5x/yr on FX.
  At 2 bps/side that's a 20 bps annual drag — small relative to a
  10-15% target return.

Intentionally not here
----------------------
- **Shorting the negative-sign assets.** The repository is long-only by
  design. A two-sided TSMOM would double gross exposure for arguably
  modest extra Sharpe in FX (where short rates compress carry on the
  short leg). Out of scope.
- **A safe-asset sleeve when all signals are off.** ``dual_momentum``
  already covers that pattern. The intentional difference here is that
  this strategy *holds cash* when nothing is trending — its job is to
  be the crisis-alpha leg of a multi-strategy portfolio, not the
  always-invested one.
- **Vol-of-vol scaling or downside-vol weighting.** Both are documented
  small improvements; both raise the parameter count. We keep this lean
  for cleaner OOS interpretation.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class TSMomentum(PortfolioStrategy):
    """Per-asset sign-based momentum with inverse-vol sizing (Moskowitz et al. 2012)."""

    name = "tsmom"

    def __init__(
        self,
        lookback: int = 126,
        vol_window: int = 60,
        vol_target_per_asset: float = 0.10,
        holding_period: int = 21,
        periods_per_year: int = 252,
        min_history: int | None = None,
    ) -> None:
        """
        Args:
            lookback: trailing window (bars) for the sign-of-return signal.
            vol_window: rolling window (bars) for the per-asset realized-vol
                estimate used in inverse-vol sizing.
            vol_target_per_asset: annualized vol contribution each long aims
                for. Must be > 0.
            holding_period: bars between rebalances. Weights computed on a
                non-rebalance bar carry forward from the last rebalance.
            periods_per_year: annualization base for vol (252 for equity
                / FX trading days, 365 for crypto).
            min_history: minimum bars of close history before an asset is
                eligible. Defaults to ``max(lookback, vol_window) + 1`` —
                the first bar at which both features are well-defined.
        """
        if lookback < 2:
            raise ValueError(f"lookback must be >= 2, got {lookback}")
        if vol_window < 2:
            raise ValueError(f"vol_window must be >= 2, got {vol_window}")
        if vol_target_per_asset <= 0:
            raise ValueError(f"vol_target_per_asset must be > 0, got {vol_target_per_asset}")
        if holding_period < 1:
            raise ValueError(f"holding_period must be >= 1, got {holding_period}")
        if periods_per_year < 1:
            raise ValueError(f"periods_per_year must be >= 1, got {periods_per_year}")
        self.lookback = int(lookback)
        self.vol_window = int(vol_window)
        self.vol_target_per_asset = float(vol_target_per_asset)
        self.holding_period = int(holding_period)
        self.periods_per_year = int(periods_per_year)
        self.min_history = (
            int(min_history) if min_history is not None else max(self.lookback, self.vol_window) + 1
        )
        self.name = f"tsmom_L{lookback}_V{vol_window}_t{vol_target_per_asset:g}_h{holding_period}"

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        # ---- 1. Per-asset signal: sign of trailing-L return.
        #     ``pct_change(L)[t]`` uses close[t] and close[t-L]; both are
        #     end-of-bar-t information. The engine adds an extra shift at
        #     execution, so the trade lands at t+1. Strictly causal.
        past_ret = close.pct_change(self.lookback)
        signal = (past_ret > 0).astype(float)

        # ---- 2. Per-asset realized annualized vol.
        daily_ret = close.pct_change()
        vol = daily_ret.rolling(self.vol_window).std(ddof=0) * float(np.sqrt(self.periods_per_year))
        # A zero (or NaN) vol estimate would produce inf weights. Mask it.
        vol = vol.replace(0.0, np.nan)

        # ---- 3. Eligibility: asset must have enough bars for both windows.
        #     ``cumsum`` of the notna indicator counts *available* bars per
        #     asset up to (and including) the current bar — strictly causal.
        history_count = close.notna().astype(int).cumsum()
        eligible = history_count >= self.min_history

        # ---- 4. Raw inverse-vol-sized long weight per asset.
        raw_w = (signal.where(eligible, 0.0) * self.vol_target_per_asset / vol).fillna(0.0)

        # ---- 5. Cap aggregate gross exposure at 1.0 (long-only, no leverage).
        #     If the inverse-vol sum is below 1.0 the strategy is intentionally
        #     under-invested — exactly the crisis-alpha behaviour we want.
        row_sum = raw_w.sum(axis=1)
        scaler = pd.Series(1.0, index=row_sum.index)
        over = row_sum > 1.0
        scaler.loc[over] = 1.0 / row_sum.loc[over]
        w = raw_w.mul(scaler, axis=0)

        # ---- 6. Holding-period gating. Carry weights between rebalances.
        if self.holding_period > 1:
            rebalance_mask = np.arange(len(w)) % self.holding_period == 0
            mask_series = pd.Series(rebalance_mask, index=w.index)
            w = w.where(mask_series, other=np.nan).ffill().fillna(0.0)

        return w
