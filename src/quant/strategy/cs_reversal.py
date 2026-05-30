"""Cross-sectional short-horizon reversal (Lo-MacKinlay / Lehmann 1990).

Economic thesis
---------------
At horizons of *one trading week or less*, the cross-section of stock
returns mean-reverts: the worst performers of the last few days
systematically outperform the best performers of the same window over
the next few days. The mechanism is microstructure, not pricing —
liquidity providers extract a spread by absorbing one-sided order flow,
and that spread shows up as a measurable reversal after the imbalance
clears.

References
----------
- Lo, A. & MacKinlay, A. C. (1990). "When are contrarian profits due
  to stock market overreaction?" *Review of Financial Studies* 3(2).
  Establishes short-horizon reversal as a robust statistical feature
  distinct from the longer-horizon momentum of Jegadeesh-Titman 1993.
- Lehmann, B. N. (1990). "Fads, martingales, and market efficiency."
  *QJE* 105(1). Documents week-over-week reversal in NYSE/AMEX listings.
- Avramov, D., Chordia, T., & Goyal, A. (2006). "Liquidity and
  autocorrelations in individual stock returns." *JoF* 61. Decomposes
  reversal into a liquidity-provision premium that survives the
  decimalization regime change.
- Da, Z., Liu, Q., & Schaumburg, E. (2014). "A closer look at the
  short-term return reversal." *Mgmt Sci* 60. Documents that the
  reversal is concentrated in the part of the return that is *not*
  driven by industry- or analyst-revision news — i.e. the noise
  component, which is exactly what a liquidity-provision story predicts.

This is **opposite in sign** to the existing ``cs_momentum`` strategy.
``cs_momentum`` longs the top decile of *one-month* returns and earns
trend-continuation; ``CSReversal`` longs the bottom decile of *one-week*
returns and earns mean reversion. The two coexist in published research
as orthogonal anomalies — formally:

    E[r_{t+1, t+h} | r_{t-k, t}]  is positive at k = 21-252 days (momentum)
                                  and negative at k = 1-5 days (reversal)

so the two strategies sit on different parts of the return-
autocorrelation curve. Their equity-curve correlation should be near
zero or modestly negative.

Why complement, not duplicate, the existing repo
------------------------------------------------
The repository's twelve existing strategies (cs_momentum, dual_momentum,
dual_momentum_v2, momentum_tilted_rp, regime, risk_parity, topk_momentum_rp,
trend_following, universal_rp, sma_crossover, grid, bb_reversion) are
twelve flavours of trend / risk-parity / single-asset Bollinger
reversion. Only ``bb_reversion`` is counter-trend, and it operates on
the *time-series* dimension of a single asset (price vs its own moving
average). ``CSReversal`` is counter-trend on the *cross-sectional*
dimension (this stock vs its peers) — a genuinely different alpha
source. A small basket where one name pops while another lags is the
canonical pairs/stat-arb setup; ranking that imbalance week over week
is the simplest portable encoding.

Signal construction
-------------------
At bar ``t`` for an asset ``i``:

  - ``r_i[t] = close_i[t] / close_i[t - lookback] - 1``  (causal,
    backward-looking; uses ``close[t]`` and ``close[t - lookback]``,
    both fully observable by close of ``t``).
  - Optional ``skip`` parameter excludes the most recent ``skip`` bars
    from the lookback (``r_i[t] = close_i[t - skip] / close_i[t - skip - lookback] - 1``).
    This protects against bid-ask bounce on day t itself: the very
    last bar's price contains microstructure noise that the strategy
    would otherwise treat as an extreme signal. The literature default
    is ``skip = 0`` for daily bars on liquid US large caps; we expose
    the knob so the strategy is testable on noisier data without
    re-implementing.
  - Eligibility: an asset enters the rank pool only after
    ``min_valid_history`` non-NaN closes — same gate as ``cs_momentum``.
  - Selection: rank assets cross-sectionally by ``r_i[t]`` ascending
    (lowest = "loser") and take the bottom ``top_k``. These become
    the long basket. Equal-weight inside the basket.
  - Rebalance: every ``holding_period`` bars. With ``lookback = 5`` and
    ``holding_period = 2``, this is the canonical "weekly formation,
    biweekly hold" Lo-MacKinlay setup.

All shifts and lags above are strictly backward-looking. The
``PortfolioEngine`` applies one further ``shift(1)`` on the produced
weights to model next-bar execution. Net: a weight published at end of
bar ``t`` is filled at the open of bar ``t+1`` and earns the return
from close of ``t+1`` onward — strictly causal.

Notable choices, with reasoning
-------------------------------
- **Long-only, not long-short.** The cleanest hedge-fund
  implementation is long losers / short winners. The repo's
  ``PortfolioEngine`` is long-only (target weights in [0, 1]). A
  long-only "buy the losers" version captures roughly half the
  long-short edge but with no borrow cost and no margin call. It is
  the version that maps to the existing infrastructure without
  modifying it; the long-short extension is a follow-up listed at the
  bottom of the research note.

- **Equal-weight inside the basket, not vol-weighted.** Short-horizon
  reversal exploits *common* mean reversion across the basket; per-name
  volatility is exactly the noise the strategy is trying to harvest.
  Inverse-vol weights would systematically underweight the assets the
  signal is loudest on. Equal weight is the literature standard.

- **No turnover penalty.** With ``holding_period >= 2`` the daily
  rebalance is implicitly capped at every 2 bars; the engine applies
  ``fees_bps`` per trade, so the cost is already in the equity curve.
  A soft turnover smoother (e.g. trade only on > 50% delta) is an
  optimization we leave out — it is parameter-tunable, and the whole
  point of using literature defaults is to stay un-tuned.

- **Rebalance cadence ffill, not at-the-bar.** Like ``cs_momentum``,
  weights between rebalances are carried forward from the last rebalance
  bar. The engine handles the at-the-bar execution shift; the strategy
  only declares the desired allocation at rebalance bars.

- **Basket trend filter (Connors-style).** Short-horizon reversal is a
  *liquidity-provision* premium that disappears in regimes where
  one-sided flow is structurally persistent — i.e. broad bear markets,
  where every dip is a continuation, not a snap-back. We gate entries
  on the equal-weight basket index being above its long-term SMA.
  When the basket is below its SMA, the strategy holds cash. This is
  the same discipline ``bb_reversion`` uses on a single asset,
  generalized to the basket level. The flag defaults to ``None`` (off,
  for backward-compatible bare Lo-MacKinlay); the recommended
  configuration on liquid US large caps uses ``trend_window = 200``,
  matching the Connors / Alvarez (2009) original and the
  ``bb_reversion`` strategy already in the repository.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class CSReversal(PortfolioStrategy):
    """Bottom-K cross-sectional reversal on a basket of long-only assets.

    Args:
        lookback: bars used to compute the return for ranking. The
            short-horizon-reversal literature targets 1-5 days on
            daily bars. ``lookback >= 2`` is required so that
            ``close.pct_change(lookback)`` is well-defined.
        skip: trailing bars dropped from the lookback window before
            ranking. ``0`` (default) uses the most recent close;
            ``1`` ranks on the *previous* day's return, which protects
            against day-t bid-ask bounce on noisier names. Must be
            non-negative.
        top_k: number of bottom-ranked assets to hold equal-weight at
            each rebalance. Must be ``>= 1``.
        holding_period: bars between rebalances. Between rebalances,
            weights are forward-filled; the engine then applies its
            own one-bar execution shift.
        min_valid_history: minimum non-NaN closes required before an
            asset is eligible. Suppresses newly-listed names whose
            first weeks' returns are dominated by IPO microstructure.
        trend_window: optional Connors-style risk-on gate. When set, an
            equal-weight basket index is built from all valid (non-NaN)
            columns, and entries are allowed *only* when the basket
            spot is above its ``trend_window``-bar SMA (both compared
            on the strictly-shifted prior bar). Set to ``None`` (default)
            to disable. Recommended value on liquid US equities is
            ``100`` or ``200``. The flag is OFF by default so the bare
            Lo-MacKinlay implementation remains the testable baseline.
    """

    name = "cs_reversal"

    def __init__(
        self,
        lookback: int = 5,
        skip: int = 0,
        top_k: int = 3,
        holding_period: int = 2,
        min_valid_history: int = 30,
        trend_window: int | None = None,
    ) -> None:
        if lookback < 2:
            raise ValueError(f"lookback must be >= 2, got {lookback}")
        if skip < 0:
            raise ValueError(f"skip must be >= 0, got {skip}")
        if top_k < 1:
            raise ValueError(f"top_k must be >= 1, got {top_k}")
        if holding_period < 1:
            raise ValueError(f"holding_period must be >= 1, got {holding_period}")
        if min_valid_history < lookback + skip + 1:
            raise ValueError(
                f"min_valid_history must be >= lookback + skip + 1 "
                f"({lookback + skip + 1}), got {min_valid_history}"
            )
        if trend_window is not None and trend_window < 2:
            raise ValueError(f"trend_window must be >= 2 or None, got {trend_window}")
        self.lookback = int(lookback)
        self.skip = int(skip)
        self.top_k = int(top_k)
        self.holding_period = int(holding_period)
        self.min_valid_history = int(min_valid_history)
        self.trend_window = None if trend_window is None else int(trend_window)
        gate = f"_t{trend_window}" if trend_window else ""
        self.name = f"cs_reversal_lb{lookback}_sk{skip}_k{top_k}_h{holding_period}{gate}"

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        if close.empty:
            return pd.DataFrame(0.0, index=close.index, columns=close.columns, dtype=float)
        # ``pct_change(lookback)`` shifted by ``skip`` is strictly backward-
        # looking. With skip > 0 the comparison is close[t - skip] vs
        # close[t - skip - lookback] — both observed by end of bar t.
        if self.skip > 0:
            ret = close.shift(self.skip).pct_change(self.lookback)
        else:
            ret = close.pct_change(self.lookback)

        # Eligibility — same pattern as cs_momentum. ``count`` is the
        # cumulative number of non-NaN closes ending at t.
        count = close.notna().astype(int).cumsum()
        eligible = (count >= self.min_valid_history) & ret.notna()
        ret_masked = ret.where(eligible, other=np.nan)

        # Rank ASCENDING — the bottom of the cross-section (worst recent
        # performer) is what we want to buy. ``method='first'`` makes
        # ties deterministic by column order.
        ranks = ret_masked.rank(axis=1, ascending=True, method="first", numeric_only=True)
        chosen = (ranks <= self.top_k).astype(float)

        # Equal-weight inside the chosen set; if fewer than top_k assets
        # are eligible, the row sums to 1 across whatever is available
        # (or to 0 = full cash if nothing is eligible).
        row_sum = chosen.sum(axis=1).replace(0, np.nan)
        w = chosen.div(row_sum, axis=0).fillna(0.0)

        # Hold for ``holding_period`` bars: only act on
        # ``bar_index % holding_period == 0`` bars; forward-fill in
        # between. This is identical to the cadence-gating in
        # cs_momentum, which the engine's execution shift respects.
        if self.holding_period > 1:
            rebalance_mask = np.arange(len(w)) % self.holding_period == 0
            w_gated = w.where(pd.Series(rebalance_mask, index=w.index), other=np.nan)
            w = w_gated.ffill().fillna(0.0)

        # ---- Optional Connors-style basket-trend filter ----
        # We compute an equal-weight basket index from the non-NaN
        # columns at each bar. Then gate weights to zero on bars where
        # the basket index is below its SMA. ``.shift(1)`` keeps the
        # filter strictly causal: the decision at bar t uses the
        # basket level and SMA observed *through* bar t-1.
        if self.trend_window is not None:
            basket = close.mean(axis=1, skipna=True)
            basket_sma = basket.rolling(self.trend_window).mean()
            risk_on = (basket > basket_sma).astype(float).shift(1).fillna(0.0)
            w = w.mul(risk_on, axis=0)

        return w
