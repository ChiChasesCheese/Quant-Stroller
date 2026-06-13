"""Cross-sectional short-horizon reversal with a market-regime filter.

Economic thesis
---------------
At horizons of a few days to a couple of weeks, cross-sectional stock
returns exhibit *negative* serial correlation: the recent winners give back
some of their gains and the recent losers bounce. This is the original
"short-term reversal" anomaly documented by

  - Jegadeesh (1990), "Evidence of Predictable Behavior of Security Returns",
    Journal of Finance — 1-month reversal on US equities.
  - Lehmann (1990), "Fads, Martingales, and Market Efficiency", QJE —
    weekly reversal earns positive return after adjusting for typical
    transaction costs.
  - Lo & MacKinlay (1990), "When Are Contrarian Profits Due to Stock Market
    Overreaction?" — decomposes contrarian profits into reversal, cross-
    autocorrelation, and risk components.

This sits at the *opposite* horizon of cs_momentum.py (Jegadeesh-Titman
1993, 3-12 month lookback): same author, different sign, different horizon.
Both anomalies are individually robust and the two are economically
distinct — momentum is about under-reaction to fundamental news, reversal
is about over-reaction to short-term liquidity shocks. The repo already
ships long-horizon momentum; this fills the short-horizon mean-reverting
slot.

Why we add a market-regime filter
---------------------------------
Naive short-horizon reversal has a well-known failure mode: in a sharp
market-wide selloff (2008-09, 2020-03, 2022-10), the biggest losers are
the highest-beta names, and "buying the biggest loser" effectively becomes
"levering into the falling knife". Filtering entries on a long-term trend
of the market index (Connors's 200-DMA rule, generalized) gates out these
regimes. When the market is below its 200-day SMA we sit in cash. The
cost is missing the fastest 2020-style bounces; the benefit is dodging
the worst tail drawdowns that have historically killed mean-reversion
books.

Construction (causal throughout)
--------------------------------
Inputs: ``close`` is the wide (ts x asset) close panel produced upstream
by ``ingest``. Optionally one column is the ``regime_asset`` (e.g. ``SPY``)
and is excluded from the tradable universe.

At bar ``t``::

    ret_L[t]   = close[t] / close[t - lookback] - 1                 # per asset
    rank[t]    = ret_L[t].rank(axis=cross-section, ascending=True)  # 1 = biggest loser
    chosen[t]  = (rank[t] <= top_k)                                 # buy bottom-k

    vol[t]     = std(close.pct_change(), vol_window)
    inv_vol[t] = 1 / vol[t]   # capped below by epsilon to avoid blow-ups
    raw_w[t]   = inv_vol[t] * chosen[t]
    w[t]       = raw_w[t] / sum(raw_w[t])   # row-normalized to sum 1

    if use_regime:
        regime_on[t] = close[regime_asset][t] > SMA(close[regime_asset], trend_window)[t]
        w[t]        *= regime_on[t]   # broadcast to 0 if regime off

The engine inside ``PortfolioEngine`` shifts ``w`` by one bar so the trade
fires at the close of ``t+1`` — the strategy never has to remember the
shift. The strategy's only contract is "do not read future bars". We
verify this by truncating the panel and asserting prefix-invariance of
the produced weights (see tests).

Why inverse-vol sizing inside the chosen set
--------------------------------------------
The 8-asset universe used in validation (SPY + 7 mega-caps) has wide vol
dispersion (NVDA / TSLA at ~50-80% annualized vs BAC at ~25%). Equal-
weighting the chosen losers lets one TSLA dip dominate portfolio risk;
inverse-vol weighting equalises *risk* contribution. This is the same
discipline used in ``risk_parity.py``. Without it the strategy's Sharpe
fluctuates strongly with whether the winning trade happened to be a
high-vol or low-vol name.

What is intentionally not here
------------------------------
- **Shorting the winners.** A symmetric long-loser / short-winner book
  is the classical Jegadeesh-Lehmann construction and would roughly
  double the gross Sharpe. We stay long-only because (a) the broker
  abstraction in this repo is long-only on equities by default, and
  (b) borrow costs / hard-to-borrow risk on individual names make the
  short leg materially harder to model than its theoretical Sharpe
  contribution suggests. The economic edge survives on the long leg
  alone (Lo-MacKinlay 1990 §3.1).
- **Daily rebalancing.** With holding_period=1 the bid-ask cost on
  small-cap or thinly-traded names eats the alpha. We default to 3
  bars (≈ Lehmann's weekly horizon scaled down) and gate with a
  vectorized mask the same way ``cs_momentum.py`` does.
- **Industry-neutralization.** Real institutional reversal books
  cross-sectionally demean within sector buckets so they aren't betting
  on "tech vs. financials" by accident. With 7 names that's overkill;
  the regime filter already handles the market-direction risk.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class CSReversal(PortfolioStrategy):
    """Long-only cross-sectional short-horizon reversal with regime gate."""

    name = "cs_reversal"

    def __init__(
        self,
        lookback: int = 5,
        top_k: int = 2,
        holding_period: int = 3,
        vol_window: int = 60,
        trend_window: int = 200,
        regime_asset: str | None = "SPY",
        use_regime: bool = True,
        asset_trend_window: int = 200,
        use_asset_trend: bool = False,
        min_valid_history: int = 60,
    ) -> None:
        """
        Args:
            lookback: bars used to compute the ranking return. Sweet spot for
                weekly-horizon reversal on US equities is 3-7 daily bars.
            top_k: number of biggest losers to hold each rebalance.
            holding_period: bars between rebalances. Acts as a soft cost
                throttle the same way ``cs_momentum.holding_period`` does.
            vol_window: rolling stdev window for inverse-vol sizing inside
                the chosen set. 60 = ~quarterly; stable but adaptive.
            trend_window: long-term SMA window of the regime asset. 200 is
                the Connors / Faber classic for daily US data.
            regime_asset: column name in ``close`` to use as the regime
                gauge (typically a broad index ETF like ``SPY``). Excluded
                from the tradable universe. Pass ``None`` to skip the
                regime filter entirely (use ``use_regime=False`` as the
                equivalent toggle when the asset is in the panel anyway).
            use_regime: master switch for the regime filter. When False the
                strategy reverts to pure short-horizon reversal — exposed
                for ablation testing, not as a running configuration.
            asset_trend_window: per-asset long-term SMA window. When
                ``use_asset_trend=True`` an asset is only eligible to be
                a "loser to buy" if it is still above its own
                ``asset_trend_window``-day SMA — the same dip-buying-in-
                uptrend discipline used in BBReversion. This excludes
                secularly-declining names from the cross-section so the
                strategy does not lever into a falling knife.
            use_asset_trend: master switch for the per-asset trend filter.
                Default ``False``: empirical validation on the 8-equity
                universe (2018-2026) showed the 200-DMA per-asset gate
                materially worsened OOS metrics by also excluding genuine
                snap-backs after the 2022 selloff. The switch is kept as
                an ablation knob — strict Connors-style users should turn
                it on; see ``research/rejected/cs_reversal.md``.
            min_valid_history: bars of non-NaN close required before an
                asset is eligible for ranking. Suppresses just-listed
                names (e.g. META starts 2012) generating wild rankings on
                their first week of trading.
        """
        if lookback < 1:
            raise ValueError(f"lookback must be >= 1, got {lookback}")
        if top_k < 1:
            raise ValueError(f"top_k must be >= 1, got {top_k}")
        if holding_period < 1:
            raise ValueError(f"holding_period must be >= 1, got {holding_period}")
        if vol_window < 5:
            raise ValueError(f"vol_window must be >= 5, got {vol_window}")
        if trend_window < 5:
            raise ValueError(f"trend_window must be >= 5, got {trend_window}")
        if asset_trend_window < 5:
            raise ValueError(f"asset_trend_window must be >= 5, got {asset_trend_window}")
        if min_valid_history < 1:
            raise ValueError(f"min_valid_history must be >= 1, got {min_valid_history}")
        self.lookback = int(lookback)
        self.top_k = int(top_k)
        self.holding_period = int(holding_period)
        self.vol_window = int(vol_window)
        self.trend_window = int(trend_window)
        self.regime_asset = regime_asset
        self.use_regime = bool(use_regime)
        self.asset_trend_window = int(asset_trend_window)
        self.use_asset_trend = bool(use_asset_trend)
        self.min_valid_history = int(min_valid_history)

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        # --- Split panel into tradable universe and the regime gauge. ---
        # The regime asset, if specified and present, is used only to compute
        # the trend filter; it never receives portfolio weight.
        regime_col = (
            self.regime_asset
            if (self.regime_asset is not None and self.regime_asset in close.columns)
            else None
        )
        tradable_cols = [c for c in close.columns if c != regime_col]
        tradable = close[tradable_cols]

        # --- Past-lookback return for ranking. Strictly backward-looking. ---
        ret_l = tradable.pct_change(self.lookback)

        # --- Eligibility: min history & non-NaN return. ---
        # ``notna().cumsum()`` counts non-NaN observations up to and including
        # the current bar. Compared with min_valid_history to allow ranking.
        count = tradable.notna().astype(int).cumsum()
        eligible = (count >= self.min_valid_history) & ret_l.notna()

        # --- Per-asset trend filter: only buy losers that are still in their
        # own long-term uptrend (Connors's "dip in uptrend" discipline). ---
        # Excludes secularly-declining names from the cross-section so the
        # strategy does not lever into a falling knife. Strictly causal: the
        # SMA at bar t uses close up to and including t, and the engine's
        # outer shift makes execution land at t+1.
        if self.use_asset_trend:
            asset_sma = tradable.rolling(self.asset_trend_window).mean()
            asset_above = tradable > asset_sma
            # Where SMA is undefined (early bars), treat as below trend -> off.
            asset_above = asset_above.fillna(False)
            eligible = eligible & asset_above

        ret_masked = ret_l.where(eligible, other=np.nan)

        # --- Rank ascending: rank 1 = biggest loser. Tie-break by col order. ---
        ranks = ret_masked.rank(axis=1, ascending=True, method="first", numeric_only=True)
        chosen = (ranks <= self.top_k) & eligible

        # --- Inverse-vol sizing inside chosen set. ---
        # Vol computed on past returns; chosen mask is applied AFTER so a
        # zero-vol asset (constant price) gets infinite raw weight but is
        # never actually selected unless it's in the bottom-k — and a
        # constant-price asset has zero pct_change so it can't be a "loser"
        # in any meaningful sense. We still clip with an epsilon for safety.
        rets = tradable.pct_change()
        vol = rets.rolling(self.vol_window).std(ddof=0)
        # Epsilon floor: 1e-6 ≈ a fraction of a basis point of daily vol.
        # Any asset with measured vol below this is effectively constant; we
        # treat its inverse-vol as the inverse of the floor to avoid 1/0.
        inv_vol = 1.0 / vol.clip(lower=1e-6)

        raw_w = inv_vol.where(chosen, other=0.0)
        row_sum = raw_w.sum(axis=1).replace(0, np.nan)
        w = raw_w.div(row_sum, axis=0).fillna(0.0)

        # --- Regime gate. Multiply each row by 1 (on) or 0 (off). ---
        # When the regime asset is missing or use_regime=False the gate is
        # always-on. The trend SMA is causal — uses close up to and including
        # bar t — and the engine's shift makes execution land at t+1.
        if self.use_regime and regime_col is not None:
            r = close[regime_col]
            trend = r.rolling(self.trend_window).mean()
            # Before trend_window history exists, regime is undefined. Treat
            # undefined as "off" — the conservative default for a long-only
            # mean-reversion book.
            regime_on = (r > trend).fillna(False).astype(float)
            w = w.mul(regime_on, axis=0)

        # --- Holding-period gating: only rebalance every holding_period bars. ---
        # Between rebalances the previous weights are carried forward. Same
        # convention as cs_momentum: rebalance at row index % H == 0.
        if self.holding_period > 1:
            rebalance_mask = np.arange(len(w)) % self.holding_period == 0
            w_gated = w.where(pd.Series(rebalance_mask, index=w.index), other=np.nan)
            w = w_gated.ffill().fillna(0.0)

        # --- Re-insert regime column (with zero weight) so the output shape
        # matches the input panel's columns exactly — the PortfolioEngine
        # requires column-equality between close and weights frames.
        if regime_col is not None:
            w[regime_col] = 0.0
            w = w[close.columns]

        return w
