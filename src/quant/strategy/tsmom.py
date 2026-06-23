"""Time-Series Momentum (TSMOM) — long-short, vol-targeted, multi-asset.

Economic thesis
---------------
For an individual asset, the sign of its trailing return predicts the sign of
its next return — across asset classes and across centuries. This is the
*time-series* version of momentum (Moskowitz-Ooi-Pedersen, "Time Series
Momentum", JFE 2012), distinct from the more familiar *cross-sectional*
momentum (Jegadeesh-Titman 1993) in three important ways:

  1. **Signal is absolute, not relative.** Each asset is judged against zero,
     not against the cross-section. A 2014-style "everything goes down" regime
     would put cs_momentum into the least-bad equities (still long); TSMOM
     correctly goes flat-or-short on every asset.
  2. **Position is signed.** Long winners, *short losers*. The cross-sectional
     long-only TopK strategy already in this repo (``cs_momentum``) can only
     capture the relative spread.
  3. **Sizing is vol-scaled.** Each asset is sized to contribute the same
     ex-ante risk — high-vol JPY and low-vol CHF carry equal weight in the
     basket. This is why TSMOM dominates equal-weight long-short:
     equal-weighting on raw exposures lets the most volatile asset hijack
     basket-level P&L.

Why FX
------
Currencies are the textbook TSMOM testbed:

  - They short symmetrically and frictionlessly (USDJPY long = JPYUSD short).
  - They have decades of clean daily quotes (Fed H10 release back to 1971).
  - The TSMOM premium in FX is decorrelated with equity and credit factors,
    so even a modest stand-alone Sharpe contributes to a portfolio.
  - **Crucially**, FX TSMOM does NOT enjoy the crypto rocketship bias that
    inflates every long-bias backtest of the last 10 years. The 2014-2015
    USD bull, the 2022 USD ramp, and the 2010-2014 carry-trade era are all
    *real* trending regimes that any honest FX TSMOM has to thread.

Literature anchors:
  - Moskowitz, Ooi, Pedersen, "Time Series Momentum" (2012) — 58 instruments
    across asset classes; Sharpe ~1.4 for a 12-month TSMOM portfolio,
    Sharpe ~0.7 for the FX-only subset.
  - Hurst, Ooi, Pedersen, "A Century of Evidence on Trend-Following
    Investing" (2017) — same effect 1880-2016 with no decay.
  - Baltas-Kosowski, "Momentum Strategies in Futures Markets and
    Trend-Following Funds" (2013) — TSMOM survives 2012-style trend
    crashes when vol-targeted; the equal-weight version doesn't.

What this is *not*
------------------
This is not the project's ``trend_following.py``. That is Donchian channel
*breakout*: signal triggers on a price crossing a rolling N-day high (event,
not state); long-only; equal-weight by count. TSMOM, by contrast, is
state-based (long if 12mo return > 0 every day, regardless of breakout);
long *or short*; vol-scaled per asset. Their daily P&L correlation on the
same universe is typically 0.3-0.5 (related but distinct factor exposures).

It is also not ``cs_momentum``. That is cross-sectional rank: pick the top-K
relative winners, ignore the absolute direction. TSMOM allows the basket to
go fully short ("flight" in a 2008 / 2022 USD ramp) or fully flat (in chop).

Signal construction
-------------------
For each asset, at each bar:

    r_t = log(close_t / close_{t-lookback})        # trailing log return
    s_t = stdev_of_daily_log_returns_over_vol_lb   # realized vol
    signal_t = sign(r_t)                           # +1 / -1
    raw_w_t = signal_t * (target_vol / s_t)        # inverse-vol size
    gross_t = sum_i |raw_w_t[i]|
    w_t = raw_w_t * min(1, max_gross / gross_t)    # cap leverage

All rolling stats use ``shift(1)``: the weight at bar t reflects only data
through t-1. The engine adds a second one-bar shift for execution at t+1
close (so total decision-to-fill lag = 1 bar, matching every other strategy
in this repo).

The vol scaling can be turned off (``vol_target=None``) to recover a clean
equal-weight TSMOM — useful as an ablation.

Rebalance cadence
-----------------
TSMOM is naturally monthly to suppress turnover. We support arbitrary
``rebalance_days`` (default 21 trading days = 1 month); on non-rebalance
days, the previous target weight is carried forward.

Default parameters (literature, not tuned)
-------------------------------------------
- ``lookback`` = 252 (Moskowitz et al.'s 12-month TSMOM)
- ``vol_lookback`` = 60 (their "ex-ante volatility" window)
- ``vol_target_annual`` = 0.10 (10% per-asset annualized vol target)
- ``max_gross_leverage`` = 1.0 (no leverage; gross exposure capped)
- ``rebalance_days`` = 21 (1 month)

These are not optimization outputs. Departures from them must be justified
on prior grounds, not on backtest performance.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.long_short_base import LongShortStrategy


class TSMOM(LongShortStrategy):
    """Time-series momentum on a multi-asset panel, long-short, vol-scaled."""

    def __init__(
        self,
        lookback: int = 252,
        vol_lookback: int = 60,
        vol_target_annual: float | None = 0.10,
        rebalance_days: int = 21,
        max_gross_leverage: float = 1.0,
        periods_per_year: int = 252,
        min_history: int = 252,
    ) -> None:
        """
        Args:
            lookback: trailing window (bars) used for the momentum sign signal.
                12-month equivalent: 252 for daily equity, 365 for daily crypto.
            vol_lookback: window for realized-vol estimation used in sizing.
                Smaller = more responsive, more turnover. Moskowitz et al. use
                an exponentially weighted estimator with center ~60 bars.
            vol_target_annual: per-asset annualized vol target. Each asset is
                sized so its ex-ante contribution is this much. ``None``
                disables vol scaling (equal-weight by sign — useful for
                ablation but not the canonical TSMOM).
            rebalance_days: trading days between rebalances. Weights are
                computed every bar but only acted upon every ``rebalance_days``;
                between rebalances the previous weight is held.
            max_gross_leverage: cap on Σ|w| per bar. When inverse-vol scaling
                would push gross above this, weights are proportionally
                rescaled down. ``1.0`` = no leverage (gross ≤ 100% of equity).
            periods_per_year: annualization factor for converting the daily
                vol target. 252 for equity / FX trading days, 365 for crypto.
            min_history: minimum bars of price history before an asset becomes
                eligible. Prevents a zero-vol new-listing from receiving an
                infinite inverse-vol weight.
        """
        if lookback < 2:
            raise ValueError(f"lookback must be >= 2, got {lookback}")
        if vol_lookback < 2:
            raise ValueError(f"vol_lookback must be >= 2, got {vol_lookback}")
        if vol_target_annual is not None and vol_target_annual <= 0:
            raise ValueError(f"vol_target_annual must be > 0 or None, got {vol_target_annual}")
        if rebalance_days < 1:
            raise ValueError(f"rebalance_days must be >= 1, got {rebalance_days}")
        if max_gross_leverage <= 0:
            raise ValueError(f"max_gross_leverage must be > 0, got {max_gross_leverage}")
        if periods_per_year < 1:
            raise ValueError(f"periods_per_year must be >= 1, got {periods_per_year}")
        if min_history < 2:
            raise ValueError(f"min_history must be >= 2, got {min_history}")

        self.lookback = int(lookback)
        self.vol_lookback = int(vol_lookback)
        self.vol_target_annual = vol_target_annual
        self.rebalance_days = int(rebalance_days)
        self.max_gross_leverage = float(max_gross_leverage)
        self.periods_per_year = int(periods_per_year)
        self.min_history = int(min_history)

        tag = f"tsmom_{lookback}"
        if vol_target_annual is not None:
            tag += f"_vt{int(vol_target_annual * 100)}"
        else:
            tag += "_eq"
        tag += f"_r{rebalance_days}"
        self.name = tag

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        if close.shape[1] == 0:
            return close.copy()

        # ---- Log returns. log(P_t/P_{t-1}) handles compounding additively
        # and is numerically stable when returns are small (FX daily moves
        # are typically <1%).
        log_close = np.log(close.astype(float))
        log_ret = log_close.diff()

        # ---- Signal: sign of trailing log return over `lookback` bars.
        # ``shift(1)`` so today's close isn't part of "today's" momentum.
        trailing_ret = (log_close - log_close.shift(self.lookback)).shift(1)
        signal = np.sign(trailing_ret)  # +1/-1/0; NaN propagates

        # ---- Vol: rolling stdev of log returns, shifted for causality.
        # ddof=0 matches the population estimator used in Moskowitz et al.
        daily_vol = log_ret.rolling(self.vol_lookback).std(ddof=0).shift(1)
        ann_vol = daily_vol * np.sqrt(self.periods_per_year)

        # ---- Inverse-vol sizing. Per-asset target weight before
        # leverage cap. When vol_target is None, weights are equal-sign
        # (±1 per asset, gross = N before cap).
        if self.vol_target_annual is not None:
            # Guard against zero vol: replace with NaN (asset excluded that bar).
            safe_vol = ann_vol.where(ann_vol > 0, other=np.nan)
            raw_w = signal * (self.vol_target_annual / safe_vol)
        else:
            raw_w = signal.copy()

        # ---- Eligibility: an asset needs ``min_history`` non-NaN closes
        # ending at or before t. Counted causally (shift(1)).
        valid_count = close.notna().astype(int).cumsum().shift(1).fillna(0)
        eligible = valid_count >= self.min_history
        raw_w = raw_w.where(eligible, other=0.0).fillna(0.0)

        # ---- Leverage cap. If Σ|w| > max_gross, scale the entire row
        # proportionally. This preserves relative sizing — the basket's
        # long/short character is untouched, only its scale.
        gross = raw_w.abs().sum(axis=1)
        scale = (self.max_gross_leverage / gross).where(gross > self.max_gross_leverage, 1.0)
        scale = scale.fillna(1.0)
        w = raw_w.mul(scale, axis=0)

        # ---- Rebalance cadence. Re-decide weights only every
        # ``rebalance_days`` bars; ffill otherwise. The offset is 0 (first
        # decision on bar 0 — irrelevant for the equity calc because that
        # bar is fully masked out by the eligibility gate anyway).
        if self.rebalance_days > 1:
            n = len(w)
            mask = pd.Series(np.arange(n) % self.rebalance_days == 0, index=w.index)
            w_gated = w.where(mask, other=np.nan)
            w = w_gated.ffill().fillna(0.0)

        return w
