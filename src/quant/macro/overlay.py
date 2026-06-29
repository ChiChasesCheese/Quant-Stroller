"""MacroRegimeOverlay — turn a macro risk-on/off state into position scaling.

This is the bridge from macro *indicators* to the *position/bull-bear management*
the rest of the stack already speaks. It is a drop-in ``ConstructFn``
(``(weights, bundle) -> weights``) so it composes with ``run_experiment`` and is
causality-gated for free by the truncation gate; it can also optionally chain
:func:`quant.portfolio.construction.vol_target` after the macro gate so the
combined book both de-risks in stress *and* targets a stable volatility.

Behavior per bar:
  * macro **risk-on**  -> keep the base book (scale 1.0)
  * macro **risk-off** -> shrink toward cash by ``risk_off_scale`` (0.0 = flat)
  * macro **unknown** (signal not warmed up) -> keep the base book; the overlay
    only ever acts on a *confident* risk-off read, never on a data gap."""

from __future__ import annotations

import pandas as pd

from quant.macro.indicators import macro_risk_off_score, macro_risk_state, macro_vol_forecast
from quant.portfolio.construction import vol_target


class MacroRegimeOverlay:
    def __init__(
        self,
        risk_on: pd.Series,
        *,
        risk_off_scale: float = 0.0,
        vol_target_annual: float | None = None,
    ) -> None:
        self.risk_on = risk_on
        self.risk_off_scale = float(risk_off_scale)
        self.vol_target_annual = vol_target_annual

    @classmethod
    def from_macro(
        cls,
        term_spread_level: pd.Series,
        vix: pd.Series,
        credit_proxy: pd.Series,
        *,
        risk_off_scale: float = 0.0,
        vol_target_annual: float | None = None,
        **kwargs: float | int,
    ) -> MacroRegimeOverlay:
        state = macro_risk_state(term_spread_level, vix, credit_proxy, **kwargs)
        return cls(state, risk_off_scale=risk_off_scale, vol_target_annual=vol_target_annual)

    def __call__(
        self, weights: pd.DataFrame, bundle: dict[str, pd.DataFrame] | None = None
    ) -> pd.DataFrame:
        return self.apply(weights, bundle)

    def apply(
        self, weights: pd.DataFrame, bundle: dict[str, pd.DataFrame] | None = None
    ) -> pd.DataFrame:
        # Align the (already-causal) state onto the weight index, carrying the last
        # known read forward. Unknown (NaN) -> treat as risk-on (scale 1.0).
        state = self.risk_on.reindex(weights.index).ffill()
        risk_off = state.apply(lambda v: v is False or v == 0)
        scale = pd.Series(1.0, index=weights.index)
        scale[risk_off] = self.risk_off_scale
        gated = weights.multiply(scale, axis=0)

        if self.vol_target_annual is not None and bundle is not None and "close" in bundle:
            returns = bundle["close"].pct_change(fill_method=None)
            gated = vol_target(gated, returns, target_vol=self.vol_target_annual)
        return gated


class MacroVolTarget:
    """Forward-aware volatility targeting — the validated use of the macro pulse.

    The consistency study found the macro state predicts *forward* volatility across
    markets, so this sizes the book to a target vol using a macro-boosted estimate
    (``macro_vol_forecast``): in risk-off the vol estimate is scaled up by ``boost``,
    shrinking positions *before* the spike shows up in trailing realized vol — unlike
    plain :func:`quant.portfolio.construction.vol_target`, which only reacts after.

    Drop-in ``ConstructFn`` (``(weights, bundle) -> weights``). Causal: the scale at
    ``t`` is lagged one bar (uses the forecast through ``t-1``), exactly like the
    reactive vol_target, so it is comparable and passes the truncation gate."""

    def __init__(
        self,
        risk_off: pd.Series,
        *,
        target_vol: float = 0.10,
        window: int = 63,
        boost: float = 0.5,
        periods_per_year: int = 252,
        max_leverage: float | None = None,
    ) -> None:
        self.risk_off = risk_off
        self.target_vol = float(target_vol)
        self.window = int(window)
        self.boost = float(boost)
        self.periods_per_year = int(periods_per_year)
        self.max_leverage = max_leverage

    @classmethod
    def from_macro(
        cls,
        term_spread_level: pd.Series,
        vix: pd.Series,
        credit_proxy: pd.Series,
        *,
        score_threshold: float = 0.5,
        target_vol: float = 0.10,
        window: int = 63,
        boost: float = 0.5,
        periods_per_year: int = 252,
        max_leverage: float | None = None,
    ) -> MacroVolTarget:
        """Build straight from the macro inputs (mirrors `MacroRegimeOverlay.from_macro`).

        The composite `macro_risk_off_score` in [0, 1] is thresholded into the boolean
        risk-off state the forward forecast boosts on (unknown/NaN -> risk-on)."""
        score = macro_risk_off_score(term_spread_level, vix, credit_proxy)
        risk_off = (score >= score_threshold).fillna(False)
        return cls(
            risk_off,
            target_vol=target_vol,
            window=window,
            boost=boost,
            periods_per_year=periods_per_year,
            max_leverage=max_leverage,
        )

    def __call__(self, weights: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return self.apply(weights, bundle)

    def apply(self, weights: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        returns = (
            bundle["close"]
            .pct_change(fill_method=None)
            .reindex(index=weights.index, columns=weights.columns)
        )
        # unscaled book return: yesterday's weights earn today's return (causal)
        port_ret = (weights.shift(1) * returns).sum(axis=1, min_count=1)
        fc = macro_vol_forecast(
            port_ret,
            self.risk_off.reindex(weights.index).ffill(),
            window=self.window,
            boost=self.boost,
            periods_per_year=self.periods_per_year,
        )
        # scale known at t uses the forecast through t-1 (lagged a day), like vol_target
        scale = (self.target_vol / fc).shift(1)
        if self.max_leverage is not None:
            scale = scale.clip(upper=self.max_leverage)
        return weights.mul(scale, axis=0)
