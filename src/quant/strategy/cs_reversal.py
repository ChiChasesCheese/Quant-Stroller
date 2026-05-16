"""Cross-sectional short-horizon reversal.

Economic thesis
---------------
At short horizons (1-10 trading days), past **losers** outperform past
**winners** within a homogeneous basket of stocks. This is the canonical
"contrarian" anomaly distinct from medium-horizon momentum (3-12 months):

  - Lehmann (1990), "Fads, Martingales, and Market Efficiency": one-week
    reversal in NYSE stocks, robust across decades and to industry / size
    controls.
  - Lo & MacKinlay (1990), "When are Contrarian Profits Due to Stock
    Market Overreaction?": decomposes contrarian profits into a
    lead-lag (cross-autocovariance) component and a within-asset
    overreaction component, both positive.
  - Jegadeesh (1990), "Evidence of Predictable Behavior of Security
    Returns": negative serial correlation in monthly returns at the
    individual-stock level, opposite-signed to Jegadeesh-Titman 1993
    (12-1 momentum) — the famous "short-term reverses, medium-term
    trends" pattern.
  - More recent: Avramov, Chordia, Goyal (2006) link the magnitude of
    reversal to trading frictions (it is largest in liquid, high-volume
    names — exactly the universe we use here).

Mechanism: at a 1-week horizon the dominant force is microstructure
(liquidity demand, inventory imbalance, bid-ask bounce in close-to-close
returns), not fundamental news. Buyers of the worst-performing names
that week supply liquidity to forced sellers and earn the reversal as
compensation. At longer horizons the fundamental drift dominates and
the sign flips to momentum.

Why this complements the repo's existing strategies
---------------------------------------------------
The repo already ships:

  - ``cs_momentum``  — buys the **top** N by trailing return (medium
    horizon, 28-day default). Mechanically *opposite* sign in the
    short-horizon regime.
  - ``dual_momentum`` / ``dual_momentum_v2`` — TSMOM + absolute gate,
    same medium-horizon trend bet.
  - ``trend_following``, ``sma_crossover`` — single-asset trend
    breakout. Procyclical.
  - ``bb_reversion`` — single-asset reversion via Bollinger bands,
    regime-conditioned by 200-day SMA. Same *direction* as this
    strategy (contrarian) but a totally different signal: per-asset
    band breach, not cross-sectional rank, and a much longer formation
    window (20 vs 5 days).

So this strategy is the **only** cross-sectional contrarian system in
the repo, and the only one whose alpha lives at the 1-2 week horizon.
The horizon separation alone should produce low return correlation
versus the existing momentum and band-reversion sleeves.

Signal construction
-------------------
At each bar t, with a universe of K assets:

  1. Past-period return per asset, with optional one-bar gap to avoid
     close-to-open microstructure spillover into the very next session:

       formation_return_i(t) = close_i(t - skip_recent)
                              / close_i(t - skip_recent - formation) - 1

     With ``skip_recent = 1`` (default), today's close is not used to
     decide today's weights; the rank is built from data through
     yesterday. With ``skip_recent = 0`` we use today's close. Either
     is causal: the engine adds another shift before execution.

  2. Optional volatility filter: estimate trailing realized vol on each
     asset; drop assets in the top ``vol_top_quantile`` fraction of
     vols before ranking. This excludes "falling knives" — the
     reversal anomaly is weaker, and bleed risk much higher, on assets
     in genuine distress. Default ``vol_top_quantile = 0.0`` means the
     filter is disabled (clean baseline).

  3. Cross-sectional rank: assets with the **lowest** formation return
     get rank 1 (best for buying). We long the bottom ``top_k``.
     Equal weight, sum = 1.0 when at least ``top_k`` valid assets exist.

  4. Holding period: weights are only updated every
     ``holding_period`` bars; in between, they are carried by ffill.
     This caps turnover at 2/holding_period per round-trip and is the
     primary lever against trading-cost erosion.

Causality discipline
--------------------
Every operation is a backward-looking ``rolling`` or ``pct_change`` on
the close panel; ``skip_recent`` is implemented by shifting the
formation window forward, never by peeking at future bars. The unit
test ``test_cs_reversal_no_lookahead`` proves that truncating the
input does not change the prefix of the output (the formal definition
of "no look-ahead").

What is intentionally *not* here
--------------------------------
- **Shorting the winners.** Symmetric long-short would in principle
  double the alpha but it doubles gross exposure and lifts costs
  substantially. The repo's portfolio engine is long-only by design,
  and the basket we validate on (5 US tech stocks) has tight borrow
  but real ETF carry costs that would have to be modeled separately.
  Long-only is the right baseline.
- **Volatility-scaled position sizing within the basket.** Equal
  weighting is the cleanest, parameter-free choice and is what
  Lehmann (1990) actually tested. Adding vol-weighting is a natural
  upgrade but introduces a second parameter (vol window).
- **Sector / industry neutralization.** When you scale beyond a
  homogeneous tech basket you'd want this; for AAPL/MSFT/AMZN/NVDA/INTC
  the basket is *already* sector-neutral by construction.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class CSReversal(PortfolioStrategy):
    """Long the worst short-horizon performers in a basket; rebalance weekly."""

    name = "cs_reversal"

    def __init__(
        self,
        formation: int = 5,
        skip_recent: int = 1,
        top_k: int = 2,
        holding_period: int = 5,
        vol_window: int = 20,
        vol_top_quantile: float = 0.0,
        trend_window: int = 200,
        use_basket_trend_filter: bool = True,
        target_vol: float = 0.20,
        vol_target_window: int = 30,
        periods_per_year: int = 252,
        min_valid_history: int = 30,
    ) -> None:
        """
        Args:
            formation: lookback window for the cross-sectional return rank.
                The Lehmann / Lo-MacKinlay sweet spot on daily data is one
                week (5 trading days); this is the default.
            skip_recent: number of most-recent bars to **drop** from the
                formation window. ``skip_recent = 1`` means today's close
                is not used in deciding today's weights — the rank is
                built from data through bar ``t - 1``. This guards
                against bid-ask bounce on the close-of-day reading
                spilling into the next bar's return. Set ``0`` to
                disable.
            top_k: number of bottom-ranked (worst-performing) assets to
                buy each rebalance, equal-weighted.
            holding_period: bars between rebalances. Weights are
                forward-filled in between. This is the primary lever
                against transaction-cost erosion.
            vol_window: trailing window for the realized-vol filter.
                Only used if ``vol_top_quantile > 0``.
            vol_top_quantile: drop the top fraction of assets by recent
                realized vol before ranking. ``0.0`` disables the
                filter (default). Values in (0, 0.5) are sensible —
                e.g. ``0.2`` drops the highest-vol 20%. Above 0.5 the
                strategy starts to throw away most of its universe and
                the rank breaks down.
            trend_window: rolling window for the basket-level trend
                filter. Connors-Alvarez 2009 use 200 trading days on
                US equities; we keep that default. Only consulted when
                ``use_basket_trend_filter = True``.
            use_basket_trend_filter: gate the strategy by the equal-
                weighted basket's position relative to its long-term
                SMA. When the basket trades **below** its long-term
                mean we go fully to cash — this is the "don't catch
                falling knives in a bear regime" guard. Long-horizon
                mean reversion strategies that ignore this systematically
                bleed in bear markets (see ``bb_reversion`` for the same
                discipline applied at the per-asset level). Default ON
                — toggle off only for ablation studies, never for
                production money.
            target_vol: annualized portfolio-vol target. We rescale
                gross weights so the trailing realized portfolio
                volatility matches this number. ``0.20 = 20%`` sits
                in the middle of institutional practice (10-30%) and
                matches ``DualMomentumV2``. ``target_vol = 0`` disables
                the vol-target.
            vol_target_window: trailing days for the realized-vol
                estimate used by the target. 30 is the AQR / Bridgewater
                convention; shorter windows (10-20) are jumpier and
                tend to over-react to single bad days.
            periods_per_year: annualization base used by the vol
                target — 252 for equities (default), 365 for crypto
                (24/7 markets). The ``CSMomentum`` analogue defaults
                to crypto convention; we default to equity here
                because the strategy's anchor market is US stocks.
            min_valid_history: minimum trailing valid closes required
                before an asset is eligible. Mirrors ``CSMomentum``.
        """
        if formation < 2:
            raise ValueError(f"formation must be >= 2, got {formation}")
        if skip_recent < 0:
            raise ValueError(f"skip_recent must be >= 0, got {skip_recent}")
        if top_k < 1:
            raise ValueError(f"top_k must be >= 1, got {top_k}")
        if holding_period < 1:
            raise ValueError(f"holding_period must be >= 1, got {holding_period}")
        if vol_window < 2:
            raise ValueError(f"vol_window must be >= 2, got {vol_window}")
        if not 0.0 <= vol_top_quantile < 1.0:
            raise ValueError(f"vol_top_quantile must be in [0, 1), got {vol_top_quantile}")
        if trend_window < 2:
            raise ValueError(f"trend_window must be >= 2, got {trend_window}")
        if target_vol < 0.0:
            raise ValueError(f"target_vol must be >= 0, got {target_vol}")
        if vol_target_window < 2:
            raise ValueError(f"vol_target_window must be >= 2, got {vol_target_window}")
        if periods_per_year < 1:
            raise ValueError(f"periods_per_year must be >= 1, got {periods_per_year}")
        self.formation = int(formation)
        self.skip_recent = int(skip_recent)
        self.top_k = int(top_k)
        self.holding_period = int(holding_period)
        self.vol_window = int(vol_window)
        self.vol_top_quantile = float(vol_top_quantile)
        self.trend_window = int(trend_window)
        self.use_basket_trend_filter = bool(use_basket_trend_filter)
        self.target_vol = float(target_vol)
        self.vol_target_window = int(vol_target_window)
        self.periods_per_year = int(periods_per_year)
        self.min_valid_history = int(min_valid_history)

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        # Formation return computed on a *shifted* close panel so that
        # the most-recent ``skip_recent`` bars do not enter the rank.
        # Both shift() and pct_change() are strictly backward-looking.
        c_lag = close.shift(self.skip_recent)
        ret = c_lag.pct_change(self.formation)

        # Eligibility: need at least ``min_valid_history`` non-NaN closes
        # *before* the current bar, AND a finite formation return.
        count = close.notna().astype(int).cumsum()
        eligible = (count.shift(1).fillna(0) >= self.min_valid_history) & ret.notna()

        # Optional realized-vol filter: drop top-quantile by vol.
        if self.vol_top_quantile > 0.0:
            log_ret = np.log(close).diff()
            vol = log_ret.rolling(self.vol_window).std()
            # Per-row vol quantile threshold (strict >, so equal-to is kept).
            q = vol.quantile(1.0 - self.vol_top_quantile, axis=1)
            # Asset i passes the vol filter at t when its vol is ≤ row threshold.
            vol_ok = vol.le(q, axis=0).fillna(False)
            eligible = eligible & vol_ok

        ret_masked = ret.where(eligible, other=np.nan)

        # Rank cross-sectionally with *ascending=True*: lowest return → rank 1.
        # ``method='first'`` deterministically breaks ties by column order.
        ranks = ret_masked.rank(axis=1, ascending=True, method="first", numeric_only=True)

        chosen = (ranks <= self.top_k).astype(float)

        # Equal-weight within the chosen set. Row sums to 1.0 when ≥1 chosen,
        # else 0 (full cash). Note: we deliberately *do not* downscale to
        # 1/top_k when fewer than top_k assets are eligible — equal-weighting
        # what we have keeps us invested.
        row_sum = chosen.sum(axis=1).replace(0, np.nan)
        w = chosen.div(row_sum, axis=0).fillna(0.0)

        # Holding-period gating: only act on rebalance bars; in between,
        # carry the last weight forward.
        if self.holding_period > 1:
            rebalance_mask = np.arange(len(w)) % self.holding_period == 0
            w_gated = w.where(pd.Series(rebalance_mask, index=w.index), other=np.nan)
            w = w_gated.ffill().fillna(0.0)

        # Basket-level trend filter. The equal-weighted basket index is the
        # natural macro state for a cross-sectional reversal strategy: when
        # the basket is below its long-term mean, dip-buying is dominated by
        # the systematic drawdown and the reversal anomaly is swamped by
        # falling-knife risk. We zero out weights in those bars.
        if self.use_basket_trend_filter:
            # Equal-weighted basket close (NaN-safe). ``mean(axis=1)`` over a
            # row containing a leading NaN naturally drops that asset.
            basket = close.mean(axis=1, skipna=True)
            basket_ma = basket.rolling(self.trend_window).mean().shift(1)
            in_uptrend = (basket.shift(1) > basket_ma).fillna(False)
            w = w.where(in_uptrend, other=0.0)

        # Portfolio-vol target. Rescale the (already trend-filtered) weight
        # vector so the trailing realized portfolio volatility matches
        # ``target_vol``. Long-only (no leverage): clip the rescale factor
        # to [0, 1] so we only ever *shrink* during high-vol episodes. This
        # is what reduces the August-2024 / March-2020 style drawdowns
        # without changing the alpha direction. ``target_vol = 0`` disables.
        if self.target_vol > 0:
            # Inline lazy import to avoid a hard dep cycle on the regime
            # module from the strategy package's __init__ surface.
            from quant.strategy.regime import realized_vol

            vol = realized_vol(
                w,
                close,
                window=self.vol_target_window,
                periods_per_year=self.periods_per_year,
            )
            scale = (self.target_vol / vol).clip(lower=0.0, upper=1.0).fillna(0.0)
            w = w.multiply(scale, axis=0)

        return w
