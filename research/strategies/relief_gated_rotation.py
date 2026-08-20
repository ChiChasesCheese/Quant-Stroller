"""Relief-gated relative rotation — condition a QQQ-vs-DIA tilt on the macro regime.

Economic thesis
---------------
Growth/tech (QQQ) and value/industrials (DIA) take turns leading depending on the
macro backdrop. When financial conditions *ease* — VIX rolling over, credit spreads
narrowing, the curve un-inverting (a "relief" regime) — long-duration growth is the
prime beneficiary and QQQ tends to lead. When conditions *tighten* into stress, the
defensive, shorter-duration cash flows of DIA hold up better.

The catch (project ``factor_timing`` memory): **naked** relative momentum between two
liquid ETFs is crowded and decays — everyone runs the same 3-6 month cross-sectional
momentum book, so the raw QQQ-vs-DIA rotation earns little after cost. The frontier is
*conditioning*: the same rotation, but gated by a macro/vol/credit **relief** state.
The sellable claim is therefore the **increment the gate adds over the naked baseline**,
which is why this module is written so the baseline is the exact same code path with
``gate_weight=0`` — you can only trust the gate if it beats its own ungated twin.

Construction (all strictly causal; the engine shifts weights one more bar)
-------------------------------------------------------------------------
For the two-column close panel ``[growth, defensive]``:

1. **Relative-momentum tilt** — ``rel = mom(growth) - mom(defensive)`` with
   ``mom = close.pct_change(lookback)``. Standardised by a trailing z-score
   (:func:`quant.macro.indicators.rolling_z`) for scale-invariance, then squashed
   through ``tanh`` into ``mom_tilt`` ∈ [-1, 1] (``+`` favours growth). This is the
   *naked* rotation signal.
2. **Relief gate** — ``relief = 1 - risk_off_score`` where ``risk_off_score`` ∈ [0, 1]
   is the causal macro composite (:func:`quant.macro.indicators.macro_risk_off_score`,
   which lags every input a bar). ``regime_tilt = 2*relief - 1`` ∈ [-1, 1]: relief
   (``+``) leans growth, stress (``-``) leans defensive. Warmup / unknown (NaN score)
   → neutral 0 (no gate action), the same "never act on a data gap" rule the macro
   overlay uses.
3. **Blend** — ``combined = (1 - gate_weight)*mom_tilt + gate_weight*regime_tilt``.
   ``gate_weight = 0`` recovers the naked-momentum baseline exactly; ``gate_weight > 0``
   conditions the rotation on the relief regime.
4. **Weights** — ``w_growth = clip(0.5*(1 + combined), 0, 1)``, ``w_defensive = 1 - w_growth``.
   A fully-invested (sums to 1), long-only two-asset book — no shorting, no leverage,
   propshop-appropriate for two ETFs.

Rebalancing every ``holding`` bars (recompute daily, act every ``holding``) throttles
turnover, mirroring :class:`~research.strategies.cs_momentum.CSMomentum`.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.macro.indicators import (
    credit_spread_proxy,
    macro_risk_off_score,
    rolling_z,
    term_spread,
)
from research.strategies.portfolio_base import PortfolioStrategy


class ReliefGatedRotation(PortfolioStrategy):
    """Regime-gated relative rotation between a growth and a defensive ETF.

    Args:
        relief_score: causal macro risk-off score ∈ [0, 1] (0 = full relief/risk-on,
            1 = full stress/risk-off), indexed by date. ``None`` disables the gate,
            leaving the naked-momentum baseline (identical to ``gate_weight=0``). The
            score must already be lagged (as :func:`macro_risk_off_score` returns it);
            this class never peeks at future macro data.
        growth_col / defensive_col: the two column labels in the close panel.
        lookback: relative-momentum lookback in bars.
        z_window: trailing window for the momentum z-score (scale normalisation).
        gate_weight: blend weight on the relief gate ∈ [0, 1]. 0 = naked baseline.
        holding: rebalance cadence in bars (signal recomputed daily, acted every ``holding``).
    """

    name = "relief_gated_rotation"

    def __init__(
        self,
        relief_score: pd.Series | None = None,
        *,
        growth_col: str = "QQQ",
        defensive_col: str = "DIA",
        lookback: int = 63,
        z_window: int = 252,
        gate_weight: float = 0.5,
        holding: int = 5,
    ) -> None:
        if lookback < 2:
            raise ValueError(f"lookback must be >= 2, got {lookback}")
        if z_window < 2:
            raise ValueError(f"z_window must be >= 2, got {z_window}")
        if not 0.0 <= gate_weight <= 1.0:
            raise ValueError(f"gate_weight must be in [0, 1], got {gate_weight}")
        if holding < 1:
            raise ValueError(f"holding must be >= 1, got {holding}")
        self.relief_score = relief_score
        self.growth_col = str(growth_col)
        self.defensive_col = str(defensive_col)
        self.lookback = int(lookback)
        self.z_window = int(z_window)
        self.gate_weight = float(gate_weight)
        self.holding = int(holding)

    @classmethod
    def from_macro(
        cls,
        term_spread_level: pd.Series,
        vix: pd.Series,
        credit_proxy: pd.Series,
        *,
        growth_col: str = "QQQ",
        defensive_col: str = "DIA",
        lookback: int = 63,
        z_window: int = 252,
        gate_weight: float = 0.5,
        holding: int = 5,
        **score_kwargs: float | int,
    ) -> ReliefGatedRotation:
        """Build straight from the raw macro series (mirrors ``MacroRegimeOverlay.from_macro``).

        ``term_spread_level`` (e.g. UST10Y - UST3M), ``vix``, and ``credit_proxy``
        (e.g. ``log(LQD/HYG)``) are fed to :func:`macro_risk_off_score`, whose output
        is the causal relief score. Extra ``score_kwargs`` pass through to it."""
        score = macro_risk_off_score(term_spread_level, vix, credit_proxy, **score_kwargs)  # type: ignore[arg-type]
        return cls(
            score,
            growth_col=growth_col,
            defensive_col=defensive_col,
            lookback=lookback,
            z_window=z_window,
            gate_weight=gate_weight,
            holding=holding,
        )

    @classmethod
    def from_macro_panel(
        cls,
        macro: pd.DataFrame,
        *,
        long_yield_col: str = "UST10Y",
        short_yield_col: str = "UST3M",
        vix_col: str = "VIX",
        hyg_col: str = "HYG",
        lqd_col: str = "LQD",
        **kwargs: object,
    ) -> ReliefGatedRotation:
        """Convenience: derive the three macro inputs from a wide ``date x series`` panel.

        ``macro`` is the frame returned by :func:`quant.data.macro.ingest.macro_panel`
        (columns are canonical ids). Builds the term spread, credit proxy, and passes
        VIX through to :meth:`from_macro`."""
        spread = term_spread(macro[long_yield_col], macro[short_yield_col])
        credit = credit_spread_proxy(macro[hyg_col], macro[lqd_col])
        return cls.from_macro(spread, macro[vix_col], credit, **kwargs)  # type: ignore[arg-type]

    def _regime_tilt(self, index: pd.Index) -> pd.Series:
        """Causal regime tilt ∈ [-1, 1] aligned to ``index`` (+ relief, - stress).

        Unknown/warmup (NaN score, or no score at all) → 0, so the gate never acts on a
        data gap and the book falls back to pure momentum there."""
        if self.relief_score is None:
            return pd.Series(0.0, index=index)
        # The score is already causal; carry the last confident read forward and treat
        # the pre-warmup gap as neutral. Reindexing onto a truncated index yields the
        # identical values on the overlap, so this stays truncation-invariant.
        score = self.relief_score.reindex(index).ffill()
        relief = 1.0 - score
        return (2.0 * relief - 1.0).fillna(0.0)

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        cols = [self.growth_col, self.defensive_col]
        if close.empty:
            return pd.DataFrame(index=close.index, columns=cols, dtype=float)
        missing = [c for c in cols if c not in close.columns]
        if missing:
            raise KeyError(f"close panel missing required columns {missing}")

        growth = close[self.growth_col]
        defensive = close[self.defensive_col]

        # (1) naked relative-momentum tilt, scale-normalised then squashed to [-1, 1].
        rel = growth.pct_change(self.lookback) - defensive.pct_change(self.lookback)
        rel_z = rolling_z(rel, self.z_window)
        mom_tilt = np.tanh(rel_z).fillna(0.0)  # warmup/NaN → 0 (neutral 50/50)

        # (2) causal relief gate, (3) blend baseline ⊕ gate.
        # ``relief_score is None`` disables the gate entirely (≡ gate_weight=0), not a
        # blend against a zero regime tilt — otherwise gate_weight would damp momentum.
        if self.relief_score is None:
            combined = mom_tilt
        else:
            regime_tilt = self._regime_tilt(close.index)
            combined = (1.0 - self.gate_weight) * mom_tilt + self.gate_weight * regime_tilt

        # (4) fully-invested long-only two-asset book (sums to 1 every bar).
        w_growth = (0.5 * (1.0 + combined)).clip(0.0, 1.0)
        w = pd.DataFrame(
            {self.growth_col: w_growth, self.defensive_col: 1.0 - w_growth},
            index=close.index,
        )

        # rebalance cadence: hold weights between rebalance bars. Position-indexed (both
        # a full and a truncated panel start at row 0), so the mask aligns on the overlap
        # and the truncation-invariance guarantee is preserved.
        if self.holding > 1:
            rebalance = np.arange(len(w)) % self.holding == 0
            w = w.where(pd.Series(rebalance, index=w.index), other=np.nan).ffill()
        return w[cols].fillna(0.0)
