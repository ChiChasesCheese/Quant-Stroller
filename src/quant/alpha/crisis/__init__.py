"""Market-level crisis / bubble-turn states (危机拐点).

A *state* here is a ``(dates,)`` float series in ``[0, 1]``, emitted
**contemporaneous** (the value at ``t`` uses only information available at
``t``), where 1 means "maximally fragile / stand down" and 0 means "risk-on".
That is exactly the contract :class:`quant.strategy.top_overlay.TopOverlay`
consumes — the overlay applies the one-bar lag, so a state that turns on at
``t`` can only change weights from ``t+1``.

Two families live here:

* **top states** — 1 = the market looks like a top (de-risk);
* **bottom states** — 1 = the market looks like a bottom (re-risk). These are
  returned with the same orientation (1 = "act"), so callers must not blindly
  add them; :func:`~quant.alpha.crisis.composite.crisis_state` knows the signs.

Design rules, pre-declared in ``research/crisis/METHODOLOGY.md``:

1. **Level does not trigger; marginal deterioration does.** "Expensive" is not a
   sell signal (Druckenmiller); a level at an extreme *that is getting worse* is.
   :func:`~quant.alpha.crisis.states.gate_on_deterioration` encodes this.
2. **Percentiles are expanding, not rolling.** Ken Fisher's judgements were
   "at a historical extreme", and an expanding rank is both faithful to that and
   strictly causal. A rolling window silently redefines "extreme" as the regime
   drifts.
3. **Warmup is NaN, never 0.** A missing read must not masquerade as risk-on
   confidence; the overlay treats NaN as "keep the base book" by design.
"""

from quant.alpha.crisis.composite import (
    CrisisComponents,
    crisis_state,
    family_scores,
    latched_state,
)
from quant.alpha.crisis.states import (
    absorption_state,
    acceleration_state,
    complacency_state,
    concentration_state,
    consensus_state,
    contagion_breadth_state,
    correlation_state,
    coupling_state,
    credit_stress_state,
    drawdown_maturity_state,
    fragility_state,
    funding_stress_state,
    gate_on_deterioration,
    leverage_state,
    liquidity_state,
    nonus_lead_state,
    oversold_state,
    term_spread_state,
    valuation_spread_state,
)

__all__ = [
    "CrisisComponents",
    "absorption_state",
    "acceleration_state",
    "complacency_state",
    "concentration_state",
    "consensus_state",
    "contagion_breadth_state",
    "correlation_state",
    "coupling_state",
    "credit_stress_state",
    "crisis_state",
    "drawdown_maturity_state",
    "family_scores",
    "fragility_state",
    "funding_stress_state",
    "gate_on_deterioration",
    "latched_state",
    "leverage_state",
    "liquidity_state",
    "nonus_lead_state",
    "oversold_state",
    "term_spread_state",
    "valuation_spread_state",
]
