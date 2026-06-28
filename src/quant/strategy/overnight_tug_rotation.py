"""Cross-sectional overnight-tug rotation across a fixed ETF basket.

Mechanism
---------
Lou-Polk-Skouras (2019, *A Tug of War: Overnight Versus Intraday Expected
Returns*) document that the firm-level "tug" — trailing overnight return minus
trailing intraday return — is persistent and *cross-sectionally* predictive:
names whose recent return has been overnight-heavy keep generating
overnight-heavy outperformance and persist as cross-section winners on a
close-to-close basis.

The single-asset `OvernightDrift` state machine tests the time-series version
(is the regime positive right now?), which collapses toward a long-bias equity
proxy because trailing tug is positive most of the time. The clean
cross-sectional version is a *rotation*: at each rebalance, rank the assets by
tug and overweight the top names; underweight (or skip) the bottom.

Strategy contract
-----------------
This is a `PortfolioStrategy`-shaped class (`target_weights(close_panel,
open_panel) -> weight_panel`), but the ABC accepts only `close`, so this class
exposes a richer `target_weights_ohlc(opens, closes)` method that the research
harness calls directly. We do not subvert the existing ABC.

Causality
---------
At rebalance bar t the ranking uses tug computed up to t (inclusive), and the
engine adds a +1 bar execution shift. Truncation-invariance is tested for
both the tug factor and this strategy.

What is intentionally *not* here
--------------------------------
- Short the bottom names. The repo has no long-short engine, and Lou-Polk-
  Skouras's short-leg evidence is weaker. Top-K long-only is the conservative
  choice.
- Free-floating universe selection. The basket is fixed at construction;
  this is a portfolio-construction problem, not a strategy one.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.overnight import IntradayReturn, OvernightReturn


class OvernightTugRotation:
    """Monthly long-only rotation: hold top-K ETFs by trailing overnight tug.

    Construction args:
        tug_window: rolling window for the per-asset overnight tug factor.
        top_k: how many names to hold at each rebalance (equal-weighted).
        rebalance_days: cadence in bars between rebalances. Acting on the
            signal less often reduces turnover/cost without changing the
            underlying ranking content.
        min_assets: minimum number of assets with a defined tug required to
            rebalance; below this we keep the prior weights.
    """

    name = "overnight_tug_rotation"

    def __init__(
        self,
        tug_window: int = 21,
        top_k: int = 3,
        rebalance_days: int = 21,
        min_assets: int = 3,
    ) -> None:
        if tug_window < 2:
            raise ValueError(f"tug_window must be >= 2, got {tug_window}")
        if top_k < 1:
            raise ValueError(f"top_k must be >= 1, got {top_k}")
        if rebalance_days < 1:
            raise ValueError(f"rebalance_days must be >= 1, got {rebalance_days}")
        if min_assets < 1:
            raise ValueError(f"min_assets must be >= 1, got {min_assets}")
        self.tug_window = int(tug_window)
        self.top_k = int(top_k)
        self.rebalance_days = int(rebalance_days)
        self.min_assets = int(min_assets)

    def _tug_panel(self, opens: pd.DataFrame, closes: pd.DataFrame) -> pd.DataFrame:
        """Wide (date x asset) panel of trailing overnight tug per asset.

        Computed *per column* via the canonical Factor (so the truncation-
        invariance test on `OvernightTug` directly covers this code path).
        """
        on_panel = {}
        id_panel = {}
        for col in closes.columns:
            sub = pd.DataFrame(
                {
                    "open": opens[col].astype(float),
                    "close": closes[col].astype(float),
                }
            )
            on_panel[col] = OvernightReturn().compute(sub)
            id_panel[col] = IntradayReturn().compute(sub)
        on_df = pd.DataFrame(on_panel, index=closes.index)
        id_df = pd.DataFrame(id_panel, index=closes.index)
        wedge = on_df - id_df
        return wedge.rolling(self.tug_window, min_periods=self.tug_window).mean()

    def target_weights_ohlc(self, opens: pd.DataFrame, closes: pd.DataFrame) -> pd.DataFrame:
        """Return wide (date x asset) target weights summing to ≤ 1.0 per row.

        On rebalance bars, ranks assets by trailing tug and writes equal
        weights to the top-K. Off rebalance bars, weights are NaN (engine /
        caller forward-fills to keep the prior allocation).
        """
        if not opens.index.equals(closes.index):
            raise ValueError("opens and closes must share the same index")
        if list(opens.columns) != list(closes.columns):
            raise ValueError("opens and closes must share the same columns")

        tug = self._tug_panel(opens, closes)
        # Shift one bar: the rebalance at t may only use tug knowable by close
        # of bar t-1. (The engine adds another +1 bar exec shift on the
        # weights themselves; this shift is on the *signal*.)
        tug_lag = tug.shift(1)

        # Rank cross-sectionally, larger = better. ties broken by column order.
        ranks = tug_lag.rank(axis=1, ascending=False, method="first", numeric_only=True)
        eligible_count = tug_lag.notna().sum(axis=1)

        chosen = (ranks <= self.top_k).astype(float)
        row_sum = chosen.sum(axis=1).replace(0, np.nan)
        w_raw = chosen.div(row_sum, axis=0).fillna(0.0)
        # Block rebalances when too few assets have a defined tug.
        w_raw = w_raw.where(eligible_count >= self.min_assets, other=np.nan)

        # Gate by rebalance cadence: only at integer multiples of rebalance_days
        # are weights *written*; other bars remain NaN and inherit (ffill) the
        # most recent rebalance.
        if self.rebalance_days > 1:
            bar_idx = np.arange(len(w_raw))
            on_rebal = (bar_idx % self.rebalance_days) == 0
            w_raw = w_raw.where(pd.Series(on_rebal, index=w_raw.index), other=np.nan)

        w = w_raw.ffill().fillna(0.0)
        return w
