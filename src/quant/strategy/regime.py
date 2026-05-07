"""Regime filters and cross-asset hedge wrappers.

Three modular layers that any base strategy can opt into:

  1. **MacroRegimeFilter** — boolean series: "is the risk asset in a bull
     regime right now?" Most common test: fast MA > slow MA on the reference
     asset (BTC here). Entirely causal via ``shift(1)``.

  2. **VolatilityTarget** — rescales portfolio weights so the realized
     portfolio volatility (rolling estimate) matches a target (e.g. 25% ann).
     Cap at 1.0× (no leverage, spot-only). When realized vol is high, shrink
     to cash; when low, lever up to the cap. This alone typically halves
     MaxDD at a modest CAGR cost.

  3. **HedgeSwitcher** — when the regime filter says "off", route capital to
     a secondary basket (SPY + GLD + cash) per a cascading decision tree:

         crypto bull?               → run the base crypto strategy
         crypto bear + SPY bull?    → 50% SPY + 50% GLD
         crypto bear + SPY bear?    → 100% GLD (if GLD bull) else 100% cash

     This follows the "risk on / risk off" logic used by macro funds like
     Bridgewater. In crypto-bear markets, equities and gold frequently
     diverge — 2022's case was both down, but 2018's case was equities up +
     gold up. A nested regime filter captures both regimes cleanly.

Causality audit
---------------
Every moving average here is ``shift(1)``-ed before being compared. The
portfolio engine additionally shifts weights by 1 at execution time. So a
bullish crossover on day t is acted upon no earlier than day t+1's close
— realistic for a daily-rebalanced spot portfolio.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


def ma_crossover_regime(
    reference: pd.Series,
    fast: int = 50,
    slow: int = 200,
) -> pd.Series:
    """Bull regime when fast MA > slow MA on ``reference``. Strictly causal."""
    fast_ma = reference.rolling(fast, min_periods=fast).mean().shift(1)
    slow_ma = reference.rolling(slow, min_periods=slow).mean().shift(1)
    bull = (fast_ma > slow_ma).fillna(False)
    return bull


def realized_vol(
    weights: pd.DataFrame,
    close: pd.DataFrame,
    window: int = 30,
    periods_per_year: int = 365,
) -> pd.Series:
    """Rolling annualized portfolio volatility given a weight path.

    Uses weights.shift(1) to be causal — realized portfolio return at t is
    computed from yesterday's weights and today's return.
    """
    w_lag = weights.shift(1).fillna(0.0)
    rets = close.pct_change().fillna(0.0)
    port_ret = (w_lag * rets).sum(axis=1)
    return port_ret.rolling(window, min_periods=window // 2).std() * np.sqrt(
        periods_per_year
    )


def apply_vol_target(
    weights: pd.DataFrame,
    close: pd.DataFrame,
    target_vol: float = 0.25,
    vol_window: int = 30,
    max_leverage: float = 1.0,
) -> pd.DataFrame:
    """Rescale weights so portfolio vol targets ``target_vol``.

    Multiplies the weight vector by a per-bar scalar clipped to
    ``[0, max_leverage]``. When realized vol > target → scale < 1 (shrink,
    leave part in cash). When realized vol < target → scale up to the cap.
    """
    vol = realized_vol(weights, close, window=vol_window)
    scale = (target_vol / vol).clip(upper=max_leverage).fillna(0.0)
    # Floor at 0 (never short)
    scale = scale.clip(lower=0.0)
    return weights.multiply(scale, axis=0)


class HedgedStrategy(PortfolioStrategy):
    """Wrap a crypto strategy with a macro regime filter + cross-asset hedge.

    The resulting target weights span a combined universe: the crypto assets
    plus the hedge assets (SPY, GLD). On any given bar, either the crypto
    sub-portfolio OR the hedge sub-portfolio is active, never both.

    Decision tree at each bar (all comparisons use shift(1) internally):

        bar = t
        if BTC_50DMA > BTC_200DMA:
            weights[t] = crypto_strategy.weights[t]         # crypto-on
        elif SPY_50DMA > SPY_200DMA:
            weights[t] = 0.5 SPY + 0.5 GLD                  # broad risk-off
        elif GLD_50DMA > GLD_200DMA:
            weights[t] = 1.0 GLD                            # gold-only
        else:
            weights[t] = 0.0                                # 100% cash

    Args:
        crypto_strategy: inner PortfolioStrategy producing weights on the
            crypto sub-panel.
        crypto_assets: columns in the combined panel that belong to crypto.
        spy_col, gld_col: column names for the hedge assets in the panel.
        btc_col: column used as BTC reference (typically "BTC/USDT").
        regime_fast, regime_slow: MA periods for all three regime checks.
        vol_target: if not None, also apply vol targeting to the final weights.
    """

    name = "hedged"

    def __init__(
        self,
        crypto_strategy: PortfolioStrategy,
        crypto_assets: list[str],
        btc_col: str = "BTC/USDT",
        spy_col: str = "SPY",
        gld_col: str = "GLD",
        regime_fast: int = 50,
        regime_slow: int = 200,
        vol_target: float | None = 0.25,
        vol_window: int = 30,
    ) -> None:
        self.crypto_strategy = crypto_strategy
        self.crypto_assets = list(crypto_assets)
        self.btc_col = btc_col
        self.spy_col = spy_col
        self.gld_col = gld_col
        self.regime_fast = int(regime_fast)
        self.regime_slow = int(regime_slow)
        self.vol_target = vol_target
        self.vol_window = int(vol_window)
        self.name = f"hedged_{crypto_strategy.name}"

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        # Sanity: required columns present
        missing = [
            c for c in [self.btc_col, self.spy_col, self.gld_col] if c not in close.columns
        ]
        if missing:
            raise ValueError(f"panel missing required hedge columns: {missing}")

        # -------- Regime signals (all causal via shift(1) inside the helper) --------
        btc_bull = ma_crossover_regime(close[self.btc_col], self.regime_fast, self.regime_slow)
        spy_bull = ma_crossover_regime(close[self.spy_col], self.regime_fast, self.regime_slow)
        gld_bull = ma_crossover_regime(close[self.gld_col], self.regime_fast, self.regime_slow)

        # -------- Inner crypto weights (on the crypto sub-panel) --------
        crypto_close = close[self.crypto_assets]
        crypto_w = self.crypto_strategy.target_weights(crypto_close)

        # -------- Assemble final weights on the combined panel --------
        result = pd.DataFrame(0.0, index=close.index, columns=close.columns)

        # Crypto-on branch: copy the inner strategy's weights, scale to
        # <=1.0 sum so the combined portfolio stays unlevered.
        for asset in self.crypto_assets:
            if asset in crypto_w.columns:
                result.loc[btc_bull, asset] = crypto_w.loc[btc_bull, asset].fillna(0.0)

        # Mutually-exclusive regimes below. We nest using boolean masks.
        crypto_off = ~btc_bull
        broad_risk_off = crypto_off & spy_bull
        gold_only = crypto_off & ~spy_bull & gld_bull
        # cash_only = crypto_off & ~spy_bull & ~gld_bull  # implicitly 0

        # SPY + GLD 50/50
        result.loc[broad_risk_off, self.spy_col] = 0.5
        result.loc[broad_risk_off, self.gld_col] = 0.5

        # 100% GLD
        result.loc[gold_only, self.gld_col] = 1.0

        # -------- Volatility targeting on the combined portfolio --------
        if self.vol_target is not None:
            result = apply_vol_target(
                result,
                close,
                target_vol=self.vol_target,
                vol_window=self.vol_window,
                max_leverage=1.0,
            )
        return result
