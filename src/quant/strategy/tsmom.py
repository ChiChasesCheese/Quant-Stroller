"""Time-Series Momentum (TSMOM) — long/short, vol-targeted, multi-asset.

Economic thesis
---------------
For each asset independently, the sign of the past 12-month return predicts
the sign of the next month's return. The effect is documented since the
1903 cotton futures (Cowles-Jones, 1937) and survives every cleanly-run
out-of-sample test since. The canonical modern reference is Moskowitz-Ooi-
Pedersen (2012) "Time Series Momentum" (JFE 104): across 58 instruments
and 25 years, a TSMOM portfolio earns Sharpe ~1.4 with very low
correlation to standard asset-class returns.

The intuition is behavioural-meets-structural:
  - Initial under-reaction to news (anchoring; slow diffusion of macro
    information across heterogeneous investor sets).
  - Followed by delayed over-reaction (trend-following capital chases
    the move and the move feeds itself).
  - In FX specifically, central-bank cycles run on months-to-years, so
    currency drifts persist over horizons that are hard to arbitrage
    away without taking carry-style risk.

Why TSMOM is genuinely orthogonal to what the repo already has
--------------------------------------------------------------
Every strategy in ``src/quant/strategy/`` is **long-only** and either
single-asset (sma_crossover, grid, bb_reversion) or long-only cross-
sectional (cs_momentum, dual_momentum, risk_parity, trend_following).
TSMOM is

  - **Long/short** — sized to be roughly dollar-neutral when half the
    universe is in uptrend and half in downtrend. The existing engines
    cannot consume signed weights; a small companion simulator lives
    in ``research/tsmom_fx_backtest.py``.
  - **Per-asset signal**, not cross-sectional ranking. Each currency
    decides independently whether it has a positive or negative trend.
    cs_momentum picks the top-K winners; TSMOM acts on every asset.
  - **Volatility-targeted at the leg level**. Each long/short leg is
    sized inverse to its rolling vol so each asset contributes equal
    risk. ``risk_parity`` does this for long-only baskets; TSMOM does
    it for a signed long/short book.

This combination — signed signal * vol-balanced sizing * per-asset
decision — is structurally different from the 12 existing strategies
and earns its slot.

Signal construction (all causal)
--------------------------------
At bar t, for each column i:

  r_lookback[t, i] = close[t-1, i] / close[t - lookback - 1, i] - 1
  s[t, i]          = sign(r_lookback[t, i])    # +1 / 0 / -1
  sigma[t, i]      = std(close.pct_change(), vol_window).shift(1)  (annualized)
  raw_w[t, i]      = s[t, i] * (target_vol / sigma[t, i])

Then aggregate. Let g[t] = sum_i |raw_w[t, i]| be gross exposure.

  if g[t] > gross_cap:   w[t, i] = raw_w[t, i] · gross_cap / g[t]
  else:                  w[t, i] = raw_w[t, i]

Finally, hold weights between rebalances (every ``rebalance_days`` bars,
ffill).

All rolling stats are ``shift(1)``-ed so today's close is not in the
window it informs about. The ``shift(1)`` on the signal itself means
the decision at end of t uses information through t-1 only. A simulator
that further shifts weights by one bar at execution introduces the
realistic next-bar-fill lag.

What is intentionally *not* here
--------------------------------
- **No equity-line vol targeting**. We size each leg to a target vol but
  do not re-scale the aggregate portfolio. With per-leg vol sizing and a
  gross-exposure cap, the portfolio vol stays in a stable range; an extra
  layer would be cosmetic and would hide the per-asset behaviour we want
  to inspect.
- **No correlation-aware risk parity**. We size by marginal vol, not by
  contribution to total portfolio variance. The off-diagonal correction
  matters for highly-correlated baskets (e.g. all USD-pairs against EUR
  during a USD shock); for the G10 FX universe across a multi-year window
  the diagonal approximation captures most of the risk balance and is
  much more robust to estimation error.
- **No look-back parameter optimization**. The 252-day window is the
  Moskowitz-Ooi-Pedersen 2012 literature default and the 60-day vol
  window is the AQR-standard. Both are exposed as arguments only for
  the parameter-stability sweep in the validation harness; the default
  configuration is not the output of an in-sample search.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class TSMOM(PortfolioStrategy):
    """Time-series momentum with per-leg vol targeting.

    **Contract note — signed weights**: unlike the other PortfolioStrategy
    implementations in this repo, ``target_weights`` returns a frame whose
    cells may be negative (short positions). The L1 row sum is bounded
    above by ``gross_cap``; the L0 (net) row sum is unconstrained. This
    extends but does not break the PortfolioStrategy ABC, which only
    requires a same-shape weights frame — the long-only assumption lives
    in ``portfolio_engine.PortfolioEngine``, which is why we ship a
    dedicated long/short simulator alongside this strategy.
    """

    name = "tsmom"

    def __init__(
        self,
        lookback_days: int = 252,
        vol_window: int = 60,
        target_vol: float = 0.10,
        gross_cap: float = 1.0,
        rebalance_days: int = 21,
        periods_per_year: int = 252,
        min_history: int | None = None,
    ) -> None:
        """
        Args:
            lookback_days: window for the trailing return that determines
                signal sign. 252 trading days ≈ 12 months is the
                Moskowitz-Ooi-Pedersen 2012 / AQR default.
            vol_window: window for the rolling realized-volatility estimate
                used in per-leg sizing. 60 days is AQR's standard.
            target_vol: annualized vol target for an individual leg. Each
                leg is sized so that, given its rolling vol, it would
                realize ``target_vol`` if held standalone. 0.10 is a
                middle-of-the-road institutional target; smaller →
                less aggressive per-leg, more cash on average.
            gross_cap: maximum L1 sum of weights (no leverage if ≤ 1.0).
                When the un-capped weights would exceed this, all legs
                are scaled down proportionally.
            rebalance_days: bars between rebalances. Default 21 ≈ monthly.
                Trading every day generates ~10x more turnover for ~no
                Sharpe gain on FX.
            periods_per_year: used only to annualize the vol estimate.
                252 for equity / FX calendars; 365 for crypto.
            min_history: minimum bars of close history before an asset
                becomes eligible. Defaults to ``lookback_days + vol_window``
                so we never act on an asset whose rolling stats are still
                warming up. Set lower for unit tests on short series.
        """
        if lookback_days < 20:
            raise ValueError(f"lookback_days too small: {lookback_days}")
        if vol_window < 10:
            raise ValueError(f"vol_window too small: {vol_window}")
        if target_vol <= 0:
            raise ValueError(f"target_vol must be > 0, got {target_vol}")
        if gross_cap <= 0:
            raise ValueError(f"gross_cap must be > 0, got {gross_cap}")
        if rebalance_days < 1:
            raise ValueError("rebalance_days must be ≥ 1")
        if periods_per_year < 1:
            raise ValueError("periods_per_year must be ≥ 1")
        self.lookback_days = int(lookback_days)
        self.vol_window = int(vol_window)
        self.target_vol = float(target_vol)
        self.gross_cap = float(gross_cap)
        self.rebalance_days = int(rebalance_days)
        self.periods_per_year = int(periods_per_year)
        self.min_history = (
            int(min_history) if min_history is not None else self.lookback_days + self.vol_window
        )

    # ------------------------------------------------------------------ #
    # PortfolioStrategy interface                                        #
    # ------------------------------------------------------------------ #

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        if close.empty:
            return close.copy().astype(float)

        # -------- Past-N return for signal direction (causal) --------
        # ``pct_change(N).shift(1)`` ensures that the value at row t is
        # determined by closes through t-1 only.
        past_ret = close.pct_change(self.lookback_days).shift(1)
        signal = np.sign(past_ret).where(past_ret.notna(), other=0.0)

        # -------- Per-asset annualized vol (causal) --------
        daily_ret = close.pct_change()
        sigma = daily_ret.rolling(self.vol_window).std().shift(1) * np.sqrt(self.periods_per_year)

        # -------- Eligibility: enough history --------
        # Use a per-column count of non-null closes through t-1.
        valid_count = close.notna().astype(int).cumsum().shift(1).fillna(0).astype(int)
        eligible = valid_count >= self.min_history
        # Also require non-degenerate vol and finite signal.
        eligible = eligible & sigma.notna() & (sigma > 0) & signal.notna()

        # -------- Raw vol-targeted weight per leg --------
        # signal * (target_vol / sigma). NaN where ineligible.
        sigma_safe = sigma.replace(0.0, np.nan)
        raw_w = (signal * (self.target_vol / sigma_safe)).where(eligible, other=0.0)

        # -------- Gross-exposure cap --------
        gross = raw_w.abs().sum(axis=1)
        scale = pd.Series(1.0, index=raw_w.index)
        over = gross > self.gross_cap
        scale[over] = self.gross_cap / gross[over]
        # Apply the scale broadcasting over columns.
        w = raw_w.mul(scale, axis=0).fillna(0.0)

        # -------- Rebalance cadence (hold between rebalance bars) --------
        if self.rebalance_days > 1:
            rebal_mask = np.arange(len(w)) % self.rebalance_days == 0
            mask_ser = pd.Series(rebal_mask, index=w.index)
            w = w.where(mask_ser, other=np.nan).ffill().fillna(0.0)

        return w
