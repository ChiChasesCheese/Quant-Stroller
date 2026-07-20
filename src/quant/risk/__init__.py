"""Factor risk model, neutralization, attribution — the Citadel-PRD F1/F3 layers.

The machinery between "a signal passed the Deflated-Sharpe gate" and "a book you would
actually run": decompose returns/risk into factor vs. idiosyncratic, neutralize a signal
against factors, and attribute realized PnL. See
``docs/superpowers/specs/2026-07-02-citadel-methodology-prd.md``.
"""

from quant.risk.attribution import PnlAttribution, attribute_pnl
from quant.risk.crisis_cost import (
    CRISIS_SPREAD_MULTIPLIERS,
    CrisisCostStressReport,
    apply_crisis_costs,
    crisis_cost_stress_report,
    crisis_spread_multiplier,
    crisis_spread_tier,
    stressed_one_way_bps,
)
from quant.risk.exposures import sector_dummies, style_exposures
from quant.risk.factor_model import FactorModel
from quant.risk.market import market_exposures, risk_config
from quant.risk.neutralize import factor_neutralize, neutralize_panel
from quant.risk.optimize import constrained_mean_variance, optimize_portfolio
from quant.risk.robust import long_only_min_variance, mean_cvar_portfolio, resampled_frontier
from quant.risk.spanning import SpanningResult, spanning_regression
from quant.risk.transient import TransientFactor, propose_transient_factor, residual_returns

__all__ = [
    "CRISIS_SPREAD_MULTIPLIERS",
    "CrisisCostStressReport",
    "FactorModel",
    "PnlAttribution",
    "SpanningResult",
    "TransientFactor",
    "apply_crisis_costs",
    "attribute_pnl",
    "constrained_mean_variance",
    "crisis_cost_stress_report",
    "crisis_spread_multiplier",
    "crisis_spread_tier",
    "factor_neutralize",
    "long_only_min_variance",
    "market_exposures",
    "mean_cvar_portfolio",
    "neutralize_panel",
    "optimize_portfolio",
    "propose_transient_factor",
    "resampled_frontier",
    "residual_returns",
    "risk_config",
    "sector_dummies",
    "spanning_regression",
    "stressed_one_way_bps",
    "style_exposures",
]
