"""Time-series momentum (TSMOM) with inverse-vol sizing.

Economic thesis
---------------
Moskowitz, Ooi & Pedersen, "Time Series Momentum" JFE 2012 documented that
an asset's *own* trailing return predicts its next-period return across 58
liquid instruments and four decades — equity indices, government bonds,
commodities, and **currencies**. The currency leg is the cleanest of the
four: FX has no positive risk premium baked in (unlike equities), no
roll-yield (unlike commodities), no duration (unlike bonds), yet TSMOM still
earns a positive Sharpe. That isolates the signal to the trend phenomenon
itself, which is why TSMOM on FX is a favourite stress-test in the
academic literature.

How TSMOM differs from the other trend/momentum strategies in this repo
-----------------------------------------------------------------------
- ``sma_crossover`` — fast vs slow SMA crossing. Path-dependent and
  noisy on choppy regimes (each MA depends on local extremes).
- ``trend_following`` (Donchian) — requires close to *break* an N-day
  high / low. Many strong trends never punch a clean new high (e.g. a
  steady slow drift), and Donchian misses those.
- ``cs_momentum``, ``dual_momentum*``, ``topk_momentum_rp`` — *cross-
  sectional*. They pick the *relative* winners; an entire universe in a
  bear market still has a "winner" and the strategy is forced to hold it.
- **TSMOM (this file)** — per-asset, absolute return test. If every asset
  in the basket has a negative 12-month return, TSMOM is 100% cash. The
  Asness-Moskowitz-Pedersen 2013 paper shows TS and XS momentum have
  correlations around 0.4-0.6 historically — they are complements, not
  substitutes. Adding TS to a XS-momentum book demonstrably reduces
  drawdowns at the same Sharpe.

Signal construction
-------------------
For each asset i and each bar t:

      ret_i[t] = close_i[t - skip] / close_i[t - skip - lookback] - 1
      pos_i[t] = 1 if ret_i[t] > 0 else 0          (long-only)

The ``skip`` is the Jegadeesh-Titman 1993 short-horizon reversal buffer:
empirically the last ~1 month of past return is contaminated by mean
reversion, so the cleanest momentum signal uses ``t-1m`` to ``t-12m``
total return rather than ``t`` to ``t-12m``. Setting ``skip=0`` recovers
the naïve formulation.

Both ``shift(skip)`` and ``pct_change(lookback)`` are strictly backward
looking. The ``PortfolioEngine`` applies an additional ``shift(1)`` at
execution time, so a positive signal computed using ``close[t]`` is acted
on no earlier than ``close[t+1]``.

Sizing — inverse realized volatility
------------------------------------
Pure long/flat sizing puts equal capital into every active position
regardless of how risky it is. In a mixed basket (low-vol G10 FX +
higher-vol crypto) that drowns out the FX signal. We instead size each
position to a fixed risk contribution:

      raw_w_i = pos_i * target_vol / sigma_i        (Moskowitz et al. 2012)

where ``sigma_i`` is the annualized rolling stdev of log returns over a
``vol_window`` (default 60d, ~ 3 months — short enough to catch vol
regime shifts, long enough to be stable). Each weight is then:

      capped at ``max_asset_weight`` so no single name dominates,
      and scaled down so row sums ≤ 1 (long-only, no leverage).

If row-sum < 1, the residual is cash — an automatic risk-off
property: when all assets are flat (or when vols spike), the portfolio
de-risks naturally without needing an external regime overlay.

Rebalance cadence
-----------------
We rebalance every ``rebalance_days`` bars (default 21 ≈ monthly). The
signal is recomputed every bar but only acted upon at the cadence. Daily
rebalancing on a TSMOM book generates 200-300 bps/year in turnover for
< 5 bps of incremental Sharpe — a bad trade.

What's intentionally not here
-----------------------------
- Shorting. The repo's PortfolioEngine is long-only by design. A real
  TSMOM book would short on a negative signal. Long-only TSMOM still
  captures all "up-trend" episodes for each asset; to capture down-
  trends as well in a long-only frame, include reciprocal series (e.g.
  USD/JPY *and* JPY/USD as separate columns).
- Multi-horizon ensemble. Moskowitz et al. average 1/3/6/12-month
  signals to reduce horizon sensitivity. We keep a single horizon for
  clarity and let parameter-stability sweeps inform robustness; an
  ensemble wrapper is one line away if needed.
- Regime overlay (close > 200d SMA). TSMOM's own sign already encodes
  the regime — by construction the position is flat in down-trends.
  Adding a second filter is double-counting and tends to *hurt* Sharpe
  in studies (it gates entries during the early stage of new trends).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class TSMomentum(PortfolioStrategy):
    """Per-asset 12-1 month momentum with inverse-vol sizing.

    Args:
        lookback: window length for the trailing return (in bars).
            252 = ~12 months on a 252-day calendar (equity / FX).
            Set to 90 for crypto (365-day calendar => ~3 months).
        skip: bars to skip at the end of the lookback window
            (Jegadeesh-Titman buffer). 0 disables the buffer.
        vol_window: window for realized vol used in sizing.
        target_vol: per-asset annualized volatility target. Each active
            position is sized to ``target_vol / sigma_i`` notional.
        max_asset_weight: hard cap on any single asset's weight, applied
            *after* inverse-vol sizing. Prevents concentration when one
            asset has very low realized vol.
        rebalance_days: bars between portfolio rebalances.
        min_history: minimum valid closes an asset needs before it
            becomes eligible. Default = lookback + skip + 20 to ensure
            the trailing-return window is fully populated.
        periods_per_year: annualization base. 252 for FX / equity;
            365 for 24/7 markets.
    """

    name = "tsmom"

    def __init__(
        self,
        lookback: int = 252,
        skip: int = 21,
        vol_window: int = 60,
        target_vol: float = 0.10,
        max_asset_weight: float = 0.40,
        rebalance_days: int = 21,
        min_history: int | None = None,
        periods_per_year: int = 252,
    ) -> None:
        if lookback < 5:
            raise ValueError(f"lookback must be >= 5, got {lookback}")
        if skip < 0:
            raise ValueError(f"skip must be >= 0, got {skip}")
        if vol_window < 5:
            raise ValueError(f"vol_window must be >= 5, got {vol_window}")
        if target_vol <= 0:
            raise ValueError(f"target_vol must be > 0, got {target_vol}")
        if not 0 < max_asset_weight <= 1:
            raise ValueError(f"max_asset_weight must be in (0, 1], got {max_asset_weight}")
        if rebalance_days < 1:
            raise ValueError(f"rebalance_days must be >= 1, got {rebalance_days}")
        if periods_per_year < 1:
            raise ValueError(f"periods_per_year must be >= 1, got {periods_per_year}")

        self.lookback = int(lookback)
        self.skip = int(skip)
        self.vol_window = int(vol_window)
        self.target_vol = float(target_vol)
        self.max_asset_weight = float(max_asset_weight)
        self.rebalance_days = int(rebalance_days)
        self.min_history = (
            int(min_history) if min_history is not None else int(lookback + skip + 20)
        )
        self.periods_per_year = int(periods_per_year)
        self.name = f"tsmom_L{lookback}_s{skip}_v{vol_window}_tv{target_vol:g}_rb{rebalance_days}"

    # ------------------------------------------------------------------
    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        # ---- 1. Per-asset trailing return with skip buffer ----
        # ref[t] = close[t - skip]; then pct_change(lookback) compares
        # ref[t] with ref[t - lookback] = close[t - skip - lookback].
        # Both are strictly backward-looking from t.
        ref = close.shift(self.skip) if self.skip > 0 else close
        ret = ref.pct_change(self.lookback)

        # ---- 2. Long-only sign: pos = 1 if past return strictly > 0 ----
        # NaN -> 0 (insufficient history / asset not listed).
        pos = (ret > 0).astype(float)

        # ---- 3. Eligibility: drop assets with too little history ----
        valid_count = close.notna().astype(int).cumsum()
        eligible = valid_count >= self.min_history
        pos = pos.where(eligible, other=0.0)

        # ---- 4. Realized vol for sizing (ann. stdev of log returns) ----
        # Use log returns: more stable for volatile assets and matches
        # the convention in the regime helpers (realized_vol in regime.py
        # uses simple returns; we use log here because the inverse-vol
        # scale factor is a sizing target, not a portfolio vol estimate).
        log_ret = np.log(close / close.shift(1))
        sigma = log_ret.rolling(self.vol_window, min_periods=self.vol_window // 2).std() * np.sqrt(
            self.periods_per_year
        )
        # Replace 0/NaN with NaN so the division produces NaN (then 0)
        # rather than inf — happens for constant-price stretches.
        sigma_safe = sigma.replace(0.0, np.nan)

        # ---- 5. Inverse-vol weight per asset ----
        # When sigma is low, target_vol / sigma is high; we cap with
        # ``max_asset_weight`` below to avoid runaway concentration.
        raw_w = pos.multiply(self.target_vol).div(sigma_safe).fillna(0.0)
        raw_w = raw_w.clip(upper=self.max_asset_weight)

        # ---- 6. Long-only, no-leverage constraint: row sum ≤ 1 ----
        # If raw row sum > 1, scale that row down. Rows ≤ 1 keep their
        # cash residual = 1 - sum (automatic de-risking).
        row_sum = raw_w.sum(axis=1)
        scale = pd.Series(1.0, index=close.index)
        over = row_sum > 1.0
        scale[over] = 1.0 / row_sum[over]
        w = raw_w.multiply(scale, axis=0)

        # ---- 7. Rebalance cadence ----
        if self.rebalance_days > 1:
            mask = np.arange(len(w)) % self.rebalance_days == 0
            w_gated = w.where(pd.Series(mask, index=w.index), other=np.nan)
            w = w_gated.ffill().fillna(0.0)

        return w
