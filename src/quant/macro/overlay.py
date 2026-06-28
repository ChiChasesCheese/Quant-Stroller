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

from quant.macro.indicators import macro_risk_state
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
