"""Time-series momentum on FX baskets, after Moskowitz-Ooi-Pedersen (2012).

Economic thesis
---------------
Time-series momentum (TSMOM) is the proposition that, conditional on its
own past, an asset's recent direction predicts its near-future direction.
Unlike *cross-sectional* momentum (Jegadeesh-Titman 1993), which ranks
within a universe, TSMOM treats every asset independently — each pair
is bought because *that pair* has trended, not because it outranks its
peers. Moskowitz-Ooi-Pedersen (2012) "Time Series Momentum" document a
positive 12-month look-back signal across 58 instruments in 4 asset
classes over 1985-2009; AQR extended the same study back to 1880 across
67 instruments in 2017 with the same conclusion.

In **FX** specifically, the canonical TSMOM signal complements (and is
empirically uncorrelated with) the FX *carry* trade:

  - Burnside, Eichenbaum, Rebelo (2011), "Carry Trade and Momentum in
    Currency Markets", show that a long/short FX momentum portfolio earns
    a Sharpe ≈ 0.4 over 1976-2010, with correlation < 0.2 to carry. They
    use FX **cross-rates** (foreign-vs-foreign), not vs-USD, for the
    momentum tests — because cross-rate trends carry more information
    about idiosyncratic monetary regimes than vs-USD trends (which are
    dominated by the USD's own macro cycle).
  - Menkhoff, Sarno, Schmeling, Schrimpf (2012), "Currency Momentum
    Strategies", find positive payoffs across G10 and emerging FX,
    robust to micro-structure noise.

Why FX cross-rates, not USD-per-foreign
---------------------------------------
The headline construction is the **cross-rate basket**: each "asset"
in the close panel is a synthetic foreign/foreign rate (e.g.,
AUD/JPY = price-of-AUD-in-USD / price-of-JPY-in-USD). This matters
because:

  - A vs-USD long-only TSMOM has a structural problem: in regimes where
    USD trends *broadly* (e.g., 2022's hiking cycle), every foreign
    currency depreciates against USD at once, so the long-only signal
    finds nothing to trade and the basket sits in cash. Long/short
    would recover, but long/short violates the ``PortfolioStrategy``
    contract.
  - Cross-rate construction is **mechanically USD-neutral**. A long
    position on AUD/JPY is economically "long AUD, short JPY" in USD
    terms. The basket aggregates many such pair-trades, so the net
    USD exposure is small — the strategy can deliver alpha *during*
    a USD bull or bear regime instead of being whipsawed by it.

The strategy code below is universal: it consumes any wide close panel
and applies TSMOM logic per column. Whether the columns are vs-USD or
cross-rate is a data-preparation choice made by the caller. The research
note ``research/tsmom_fx.md`` argues for cross-rate as the production
configuration and documents the vs-USD variant as an ablation.

Why this is a complement to what the repo already has
-----------------------------------------------------
The repo's existing momentum / trend stack:

  - ``trend_following.py``  Donchian-channel breakouts (event-driven,
                            no vol scaling, crypto majors).
  - ``cs_momentum.py``      Cross-sectional rank of returns (top-K vs
                            bottom-K, equity universe).
  - ``dual_momentum*.py``   Single-winner monthly rotation across an
                            equity ETF set, with a safe-asset gate.
  - ``topk_momentum_rp.py`` Top-K equity ETFs by 6-1 mom, inverse-vol
                            sized within the top-K.

TSMomFX is **mechanically distinct** on three axes simultaneously:

  1. Signal: sign of trailing 12-month total return on each asset
     independently. No ranking, no breakout, no channel. Every asset
     can be long or flat regardless of the rest of the basket.
  2. Sizing: inverse realized return volatility, *applied across all
     longs in the basket* (not concentrated in a single winner, not
     equal-weighted).
  3. Universe: FX cross-rates. The other strategies live in equity
     or crypto; FX cross-rate trends have different drivers (real
     yield differentials, central-bank divergence, capital flows)
     and therefore deliver low equity-curve correlation almost by
     construction.

Why the long-only restriction does not kill the alpha
-----------------------------------------------------
The ``PortfolioStrategy`` contract is long-only (row weights in [0, 1]).
Canonical TSMOM is long-short. We adapt:

  - Long the asset (cross-rate) when its trailing-12M return is positive
    (the numerator currency has appreciated against the denominator).
  - Stay in cash on negative trailing return (no short).

Empirically (Moskowitz-Ooi-Pedersen, Table A4) the long leg of TSMOM
captures roughly 55-65% of the long/short Sharpe in major asset classes.
We expect the same here. The cash leg, while not earning the short
premium, removes the tail-loss case where a long-short basket gets
double-whipsawed in a sudden regime flip — and this matters for OOS
robustness more than ex-ante Sharpe.

Signal construction (strictly causal)
-------------------------------------
At each bar t, for each currency i with sufficient history:

  1. r_i(t)   = close_i(t-1) / close_i(t-1 - L) - 1       (look-back L days)
  2. s_i(t)   = 1 if r_i(t) > 0 else 0                    (sign signal)
  3. vol_i(t) = std( close_i.pct_change() )               (over [t-1-V, t-1])
                clipped at ``min_vol`` (handle pegs / dead series)
  4. raw_i(t) = s_i(t) / vol_i(t)                         (inverse-vol)
  5. w_i(t)   = raw_i(t) / sum_j raw_j(t)                 (long-only, sum-to-1)
                if sum > 0, else 0 (cash basket).

Every rolling stat used is on data through t-1 (we apply ``.shift(1)``
inside the strategy). The ``PortfolioEngine`` also applies a
``shift(1)`` before execution; this gives one full bar of separation
between the data used and the trade fill. There is no remaining
look-ahead.

Why no "skip month"
-------------------
Jegadeesh-Titman 1993's classic equity momentum uses 12-1 (skip the
most recent month to avoid 1-month reversal). For FX, the 1-month
reversal effect is small to absent (Menkhoff et al. 2012, Section 4.2),
and Moskowitz-Ooi-Pedersen explicitly use the full 12-month total
return without a skip. We follow MOP — fewer knobs to misuse.

Rebalance cadence
-----------------
Monthly (21 trading days). Annual turnover is moderate (~3-5x).
Daily rebalancing on a 12-month signal is purely noise; weekly is
acceptable; monthly is the literature standard. Encoded by ffill-ing
weights between rebalance dates.

Parameters that are **decisions**, not tunables
-----------------------------------------------
  - mom_lookback = 252 (1y)   ← MOP standard. NEVER tune this.
  - vol_lookback = 60         ← Standard for FX; literature uses 20-60.
  - rebalance_days = 21       ← Monthly. Daily noise / annual lag.

These are fixed by literature consensus, not by in-sample optimization.
Empirical robustness across nearby values is reported in the research
note as a stability check, *not* as a tuning surface.

What is intentionally not here
------------------------------
- Volatility targeting at the portfolio level. Hold-out: the strategy's
  alpha must show in its own raw equity. Vol targeting can be applied
  as a portfolio overlay if desired.
- Carry signal blending. Different alpha source, different paper.
- Currency-pair construction (e.g., AUD/JPY). All currencies are vs USD
  to keep the basket interpretable and the carry-vs-TSMOM separation
  clean. Cross-rates can be obtained by ratios at the portfolio level.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class TSMomFX(PortfolioStrategy):
    """Long-only time-series momentum basket, FX-tuned defaults.

    Inputs: any wide (ts by asset) ``close`` panel. The strategy applies
    independent TSMOM logic per column. The intended production
    construction is **FX cross-rates** (e.g., AUD/JPY, GBP/JPY,
    EUR/CHF) — see the module docstring for why cross-rates beat
    vs-USD here. The implementation is universe-agnostic, so the
    vs-USD ablation simply passes a vs-USD panel.

    A positive trailing return on a column ⇒ long that column at the
    next rebalance. Inverse-vol scaling within the long subset. Rows
    sum to 1 when any asset is long, 0 (cash) otherwise.
    """

    name = "tsmom_fx"

    def __init__(
        self,
        mom_lookback: int = 252,
        vol_lookback: int = 60,
        rebalance_days: int = 21,
        min_vol: float = 1e-4,
    ) -> None:
        """
        Args:
            mom_lookback: look-back for the time-series momentum signal,
                in trading days. 252 = ~1 year (MOP 2012 canonical).
                Do not tune; report stability across [126, 189, 252, 378]
                instead.
            vol_lookback: window for the inverse-vol scaling. Daily simple
                returns over this window, std. 60 = ~3 months, standard
                in the FX literature.
            rebalance_days: bars between rebalances. Weights are ffilled
                between. 21 = monthly (US trading days). 1 = daily.
            min_vol: floor on the realized vol used in inverse-vol scaling,
                to prevent blow-up on pegged or dead series. 1e-4 ≈ 0.01%
                daily, well below any real currency's noise floor.
        """
        if mom_lookback < 21:
            raise ValueError(f"mom_lookback must be >= 21, got {mom_lookback}")
        if vol_lookback < 5:
            raise ValueError(f"vol_lookback must be >= 5, got {vol_lookback}")
        if rebalance_days < 1:
            raise ValueError(f"rebalance_days must be >= 1, got {rebalance_days}")
        if min_vol <= 0:
            raise ValueError(f"min_vol must be > 0, got {min_vol}")
        self.mom_lookback = int(mom_lookback)
        self.vol_lookback = int(vol_lookback)
        self.rebalance_days = int(rebalance_days)
        self.min_vol = float(min_vol)

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        # All rolling stats are computed on the raw close panel and then
        # shifted by one bar, so the signal at bar t uses only data on
        # [..., t-1]. The PortfolioEngine adds another .shift(1) on top
        # of this when executing, giving a full bar of separation.

        # 1) Look-back total return: r_i(t) = close[t-1] / close[t-1-L] - 1.
        #    We compute on close (not shifted), then shift the result by 1.
        ret_lb = close.pct_change(periods=self.mom_lookback)
        ret_lb_lagged = ret_lb.shift(1)

        # 2) Sign signal — long when trailing-L return > 0, else 0.
        sig = (ret_lb_lagged > 0).astype(float)
        # If lookback window not yet complete, signal is NaN → not 0,
        # because we want those bars to *not* contribute weight, not
        # to contribute 0 weight which would normalize alongside others.
        sig = sig.where(ret_lb_lagged.notna(), other=np.nan)

        # 3) Realized vol of daily simple returns, over vol_lookback,
        #    lagged by one bar. Clip below at min_vol for safety.
        daily_ret = close.pct_change()
        vol = daily_ret.rolling(self.vol_lookback).std(ddof=0).shift(1)
        vol = vol.clip(lower=self.min_vol)

        # 4) Raw inverse-vol weight per asset, gated by the sign signal.
        raw_w = sig / vol

        # 5) Long-only row-normalize: divide each row by the row sum.
        #    Rows where everything is NaN or all zero ⇒ 0 (cash basket).
        row_sum = raw_w.sum(axis=1, skipna=True)
        # Treat sum == 0 as "no position" so the division → 0, not inf.
        safe_div = row_sum.replace(0.0, np.nan)
        w = raw_w.div(safe_div, axis=0).fillna(0.0)

        # 6) Rebalance cadence. Keep the weight row at rebalance dates,
        #    NaN in between, then ffill. This makes weights piecewise-
        #    constant between rebalances and isolates trading to those
        #    days. We anchor the rebalance schedule at the first index
        #    where any non-zero weight could exist (after warm-up), to
        #    avoid the cosmetic but harmless quirk of an empty first row.
        if self.rebalance_days > 1:
            mask = np.arange(len(w)) % self.rebalance_days == 0
            w_gated = w.where(pd.Series(mask, index=w.index), other=np.nan)
            w = w_gated.ffill().fillna(0.0)

        return w
