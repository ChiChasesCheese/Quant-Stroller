"""YieldCurveSectorRotation — long-short 9-sector rotation driven by the yield curve.

Economic thesis
---------------
The slope of the US Treasury yield curve (``10Y - 3M``) is one of the most
robust leading indicators of the real economy: an *inverted* curve
(``spread < 0``) has preceded every US recession since 1970 with only one
false positive (mid-1960s). During inversions, cyclical sectors —
industrials, materials, financials, consumer discretionary, technology,
energy — decline sharply as forward growth expectations collapse. Defensive
sectors — consumer staples, utilities, health care — see coincident bid
because their earnings are inelastic to the business cycle. When the curve
resteepens, the opposite rotation dominates: cyclicals lead the recovery,
defensives lag.

The mechanism is well-documented:

- Estrella & Mishkin (1998) — *Predicting US Recessions: Financial Variables
  as Leading Indicators*. The 10y-3m term-spread outperforms every other
  standalone recession predictor at 12-month horizons.
- Bansal, Connolly, Stivers (2014) — *The Stock-Bond Return Relation and
  the Business Cycle Beat*. Sector betas to the business cycle switch sign
  precisely at yield-curve regime changes.
- Sassetti & Tani (2006), Perold-Sharpe classical tactical-asset-allocation
  literature — GICS-cyclical vs defensive returns spread widens as the term
  spread narrows.

Because the sector classifications are set by S&P/MSCI (not by us), and
the yield-curve signal is a single macro series, there is no per-name
picking, no fit parameter over training data, and no data-snooping surface
for optimization to grip on to. The only free parameter is the z-score
window (fixed at 5 years, ~ one business cycle) and the rebalance cadence
(fixed monthly, matching the timescale at which the yield curve moves).

Distinct from prior repo work
-----------------------------
- **Not** cross-sectional momentum (`cs_momentum`, `topk_momentum_rp`): the
  ranking signal is *macro* (yield curve), not trailing return. Momentum
  buys the winners; this strategy buys whichever *group* — cyclicals or
  defensives — the yield-curve regime predicts should lead.
- **Not** TSMOM / trend-following: no own-price trend is used anywhere.
- **Not** vol-managed timing (BACKLOG #28/#45): does not scale exposure by
  realized vol; instead switches *composition* of a sector basket.
- **Not** pairs / cointegration: no z-score spread between two names; the
  allocation is a group-neutral rotation across a nine-asset basket.
- **Not** a calendar / turn-of-month artifact: the signal is continuously
  observable, no seasonal masking.

The repo has never held a cross-sector L/S sleeve of any kind; the
sector-ETF universe was in the baseline data but no strategy consumed it.

Signal construction
-------------------
1. **Term spread**: ``s_t = UST10Y_t - UST3M_t`` (percentage points).
2. **Rolling z-score**: ``z_t = (s_t - mean_5y(s)) / std_5y(s)`` on a 1260-
   business-day window. This captures where the curve stands *relative to
   its own multi-cycle distribution* rather than a fixed threshold, so the
   strategy adapts to secular shifts in the average slope.
3. **Signal**: ``sigma_t = clip(z_{t-1}, -1, +1)``.
   - The ``shift(1)`` makes ``sigma_t`` fully known at end of day ``t-1``. The
     engine adds another shift before trading, so weights are executed at
     the earliest at the close of ``t``.
   - The ``clip(±1)`` bounds the position size independent of how extreme
     the curve becomes. No tuned scaling constant.
4. **Sector betas** (group-neutral, sum = 0):
   - Cyclicals beta = +1/6 each (6 sectors): XLB, XLE, XLF, XLI, XLK, XLY
   - Defensives beta = -1/3 each (3 sectors): XLP, XLU, XLV
   - Group sums: +1 and -1 → dollar-neutral by construction.
5. **Weights**: ``w_{i,t} = 0.5 * sigma_t * beta_i`` — long cyclicals & short
   defensives when the curve is steep (sigma_t > 0), and the opposite when
   inverted (sigma_t < 0). The ``0.5`` scaling puts gross exposure at 1.0 when
   sigma_t saturates (sum|w| = 0.5*(6*1/6 + 3*1/3) = 1.0).

Rebalance cadence
-----------------
Weights are recomputed daily but only refreshed every ``rebalance_days``
bars. Monthly (21) is the default: the yield curve moves in decade cycles,
so month-to-month noise adds turnover without changing information. The
research script reports turnover so readers can judge realism.

Caveats & known failure modes
-----------------------------
- 2008 GFC: the curve was *steepening* going into it (Fed cutting) —
  ``sigma_t > 0`` → OW cyclicals, UW defensives — precisely into the crash.
  The signal is a *forward* recession indicator, not a coincident one.
  Reported honestly in the research note.
- 2023-2025: the curve has been persistently inverted while cyclicals /
  tech ripped on AI. A macro-regime rotation is unaware of narrative-
  driven leadership; expect a drag in this window.
- Sector classifications are treated as fixed; some sectors have drifted in
  character (energy = late-cycle inflation hedge more than cyclical after
  2015; tech = growth more than cyclical since 2008). The strategy uses
  the canonical grouping regardless.

References
----------
Estrella & Mishkin (1998); Bansal, Connolly, Stivers (2014); Perold &
Sharpe (1988) — *Dynamic Strategies for Asset Allocation*. The 10y-3m
spread as a cycle predictor is documented in the New York Fed's own
recession-probability model since 1996.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

if TYPE_CHECKING:
    from quant.backtest.engine import SignalFn


class YieldCurveSectorRotation:
    """Cross-sector L/S rotation, tilted by the term-spread z-score.

    Not a subclass of :class:`quant.strategy.portfolio_base.PortfolioStrategy`
    because that ABC's contract requires ``row sum in [0, 1]`` (long-only),
    while this strategy is intentionally dollar-neutral long-short. The
    ``target_weights`` signature and semantics otherwise match: causal,
    aligned to the input's index and columns, engine-agnostic.
    """

    name = "yc_sector_rotation"

    CYCLICALS: tuple[str, ...] = ("XLB", "XLE", "XLF", "XLI", "XLK", "XLY")
    DEFENSIVES: tuple[str, ...] = ("XLP", "XLU", "XLV")

    def __init__(
        self,
        term_spread: pd.Series,
        *,
        z_window: int = 1260,
        rebalance_days: int = 21,
        gross_target: float = 1.0,
        clip_z: float = 1.0,
    ) -> None:
        """
        Args:
            term_spread: daily series of ``10Y - 3M`` yield-curve spread,
                UTC-indexed. Missing days are forward-filled internally
                before z-scoring so weekends / holidays don't leak.
            z_window: rolling window in days for the z-score. 1260 ~ 5y
                (~one business cycle).
            rebalance_days: bars between weight refreshes. 21 ~ monthly.
            gross_target: scaling of sum|w| when the z-signal saturates at
                ``±clip_z``. Default 1.0 (100% gross, dollar-neutral).
            clip_z: symmetric bound applied to the z-score before it drives
                weights. Prevents extreme curve moves from over-sizing.
        """
        if z_window < 60:
            raise ValueError(f"z_window={z_window} is below the minimum 60 (~ 3 months)")
        if rebalance_days < 1:
            raise ValueError("rebalance_days must be >= 1")
        if gross_target <= 0:
            raise ValueError(f"gross_target must be > 0, got {gross_target}")
        if clip_z <= 0:
            raise ValueError(f"clip_z must be > 0, got {clip_z}")
        if not isinstance(term_spread, pd.Series):
            raise TypeError(
                f"term_spread must be a pandas Series, got {type(term_spread).__name__}"
            )
        self.term_spread = term_spread.sort_index()
        self.z_window = int(z_window)
        self.rebalance_days = int(rebalance_days)
        self.gross_target = float(gross_target)
        self.clip_z = float(clip_z)

    def _sector_betas(self) -> dict[str, float]:
        """Group-neutralized cyclicality coefficients (sum = 0)."""
        n_cyc = len(self.CYCLICALS)
        n_def = len(self.DEFENSIVES)
        betas: dict[str, float] = {}
        for c in self.CYCLICALS:
            betas[c] = 1.0 / n_cyc
        for d in self.DEFENSIVES:
            betas[d] = -1.0 / n_def
        return betas

    def signal(self, index: pd.DatetimeIndex) -> pd.Series:
        """Causal signal ``sigma_t = clip(z_{t-1}, -clip_z, +clip_z) / clip_z``.

        Rescaled to ``[-1, +1]`` so weight scaling is independent of ``clip_z``.
        """
        # Align term spread to the requested (sector-price) index and ffill
        # weekends/holidays. Weight refresh is monthly, so intra-month gaps
        # in the spread series are inconsequential.
        s = self.term_spread.reindex(index.union(self.term_spread.index)).ffill().reindex(index)
        z = (s - s.rolling(self.z_window, min_periods=self.z_window // 2).mean()) / s.rolling(
            self.z_window, min_periods=self.z_window // 2
        ).std(ddof=0).replace(0.0, np.nan)
        # Strict causality: value at t reflects information up to t-1 only.
        z = z.shift(1)
        clipped = z.clip(lower=-self.clip_z, upper=self.clip_z) / self.clip_z
        return clipped

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        """Compute L/S weight panel aligned to ``close``.

        Weight construction:

        - ``w_i,t = gross_target/2 * sigma_t * beta_i * dir_i`` where ``dir_i = 1``
          for cyclicals, ``dir_i = -1`` for defensives (baked into beta).
        - Sectors not present in ``close`` get zero weight.
        - Weights not corresponding to a sector on our list get zero weight
          (protects against accidental universe contamination).
        - Weight rows sum to ~ 0 (dollar-neutral).
        - Gross exposure ``sum|w|`` = ``gross_target`` when |sigma| = 1.
        """
        sig = self.signal(close.index)
        betas = self._sector_betas()

        # scale so that sum|w| = gross_target at |sigma| = 1
        scale = self.gross_target / 2.0

        w = pd.DataFrame(0.0, index=close.index, columns=close.columns)
        for sym, beta in betas.items():
            if sym not in close.columns:
                continue
            w[sym] = scale * sig * beta

        # zero-out weights on bars where the sector is not yet listed
        w = w.where(close.notna(), other=0.0)

        # rebalance gating: recompute only every ``rebalance_days`` bars,
        # ffill in between. First bar (idx 0) refreshes.
        if self.rebalance_days > 1:
            rebal_mask = np.arange(len(w)) % self.rebalance_days == 0
            w_gated = w.where(pd.Series(rebal_mask, index=w.index), other=np.nan)
            w = w_gated.ffill()

        # warmup: any bar before the z-window fills is NaN → treat as flat.
        # (Engine convention: 0 = no position; NaN would poison the equity calc.)
        return w.fillna(0.0)


def yc_sector_signal_fn(
    term_spread: pd.Series,
    *,
    z_window: int = 1260,
    rebalance_days: int = 21,
    gross_target: float = 1.0,
    clip_z: float = 1.0,
) -> SignalFn:
    """Adapter that returns a ``SignalFn`` for :func:`run_experiment`.

    The harness expects ``signal_fn(bundle) -> weights``; this closure
    binds ``term_spread`` into the callable and reads ``bundle['close']``
    at run time.
    """
    strat = YieldCurveSectorRotation(
        term_spread,
        z_window=z_window,
        rebalance_days=rebalance_days,
        gross_target=gross_target,
        clip_z=clip_z,
    )

    def _fn(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return strat.target_weights(bundle["close"])

    return _fn
