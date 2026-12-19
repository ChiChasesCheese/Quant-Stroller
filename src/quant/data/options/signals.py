"""VRP / skew regime signals — turn option-vol panels into a causal de-risking overlay.

Honest positioning (project memory: "VRP>0 is the only usable risk-reduction overlay"): the option book
is not a tradable sell-side venue here, so these are *overlay* inputs that gate a long
underlying-index / ETF book, never a naked option-seller PnL.

Mechanism. VRP = IV - RV (annualized vol points). A healthy positive VRP means implied
sits above subsequently-realized risk — the calm regime an index book wants to stay long
through. The gate goes *risk-off* (shrinks the book) when either
  1. VRP compresses / inverts — its trailing z-score drops below a floor (realized starts
     outrunning implied: complacency breaking), or
  2. put-call skew blows out — its trailing z-score spikes (crash-insurance demand surging).
Both sub-signals are lagged one bar and use only trailing windows, so the state at ``t`` is
knowable at the close of ``t-1`` (same causal discipline as :mod:`quant.macro.indicators`,
whose :func:`rolling_z` is reused)."""

from __future__ import annotations

import pandas as pd

from quant.macro.indicators import rolling_z
from quant.macro.overlay import MacroRegimeOverlay


def vrp_from_iv(
    iv: pd.DataFrame | pd.Series, rv: pd.DataFrame | pd.Series
) -> pd.DataFrame | pd.Series:
    """Variance risk premium in vol points: ``IV - RV`` (both annualized vol fractions).

    Positive = option sellers paid above realized (insurance premium intact); negative =
    realized risk exceeds what implied priced (stress). Aligned on the shared index."""
    return iv - rv


def putcall_skew(
    call_iv: pd.DataFrame | pd.Series, put_iv: pd.DataFrame | pd.Series
) -> pd.DataFrame | pd.Series:
    """Put-call implied-vol skew ``put_iv - call_iv`` — the tail/crash-insurance bid."""
    return put_iv - call_iv


def vrp_risk_off_score(
    vrp: pd.Series,
    skew: pd.Series | None = None,
    *,
    vrp_window: int = 252,
    skew_window: int = 252,
    vrp_z_threshold: float = -0.5,
    skew_z_threshold: float = 1.0,
) -> pd.Series:
    """Causal risk-off score in ``[0, 1]`` — mean of the firing flags.

    All inputs are lagged one bar before scoring:

    1. **VRP negative** — the lagged VRP *level* below 0 (realized risk has outrun implied:
       insurance premium exhausted — the absolute stress tell that persists even when a
       z-score's trailing window has re-centred on the low regime)
    2. **VRP compressed** — trailing z-score of VRP *below* ``vrp_z_threshold`` (falling
       fast relative to its own recent history)
    3. **skew blowout** — trailing z-score of put-call skew *above* ``skew_z_threshold``
       (only when a ``skew`` series is supplied)

    ``0`` = calm (nothing firing), ``1`` = full stress. The leading window before the
    z-scores warm up is NaN (the overlay treats NaN as risk-on: never act on a data gap)."""
    vrp_lag = vrp.shift(1)
    zv = rolling_z(vrp_lag, vrp_window)
    flags = [(vrp_lag < 0).astype(float), (zv < vrp_z_threshold).astype(float)]
    if skew is not None:
        zs = rolling_z(skew.reindex(vrp.index).shift(1), skew_window)
        flags.append((zs > skew_z_threshold).astype(float))
    warm = zv.notna()
    score = pd.concat(flags, axis=1).mean(axis=1)
    return score.where(warm)


class VrpRegimeOverlay(MacroRegimeOverlay):
    """A :class:`~quant.macro.overlay.MacroRegimeOverlay` driven by the VRP/skew score.

    Reuses the macro overlay's ``(weights, bundle) -> weights`` de-risking multiply (drop-in
    ``ConstructFn``, causality-gated by the harness truncation gate) — only the regime
    *source* differs, so there is one scaling code path, not two. ``risk_off_scale=0.0``
    goes flat in stress; ``0.5`` half-sizes."""

    @classmethod
    def from_vrp(
        cls,
        vrp: pd.Series,
        skew: pd.Series | None = None,
        *,
        threshold: float = 0.5,
        risk_off_scale: float = 0.0,
        vol_target_annual: float | None = None,
        vrp_window: int = 252,
        skew_window: int = 252,
        vrp_z_threshold: float = -0.5,
        skew_z_threshold: float = 1.0,
    ) -> VrpRegimeOverlay:
        score = vrp_risk_off_score(
            vrp,
            skew,
            vrp_window=vrp_window,
            skew_window=skew_window,
            vrp_z_threshold=vrp_z_threshold,
            skew_z_threshold=skew_z_threshold,
        )
        risk_on = (score < threshold).where(score.notna())
        return cls(risk_on, risk_off_scale=risk_off_scale, vol_target_annual=vol_target_annual)

    def scale(self, index: pd.Index) -> pd.Series:
        """The per-bar book-scale series on ``index`` (1.0 risk-on / ``risk_off_scale`` off).

        Exposed so an eval can fold the gate into a single-column signal without a full
        weight frame — the same state :meth:`apply` multiplies by, on demand."""
        state = self.risk_on.reindex(index).ffill()
        risk_off = state.apply(lambda v: v is False or v == 0)
        s = pd.Series(1.0, index=index)
        s[risk_off] = self.risk_off_scale
        return s
