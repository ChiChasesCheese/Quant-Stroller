"""Portfolio construction + market-risk models + the Citadel-style pod book.

Pure, causal functions on (dates x tickers) return panels and (tickers x tickers)
covariance matrices. No look-ahead: every estimate at date t uses only data <= t.

- `covariance`: sample / Ledoit-Wolf shrinkage covariance, portfolio volatility.
- `construction`: vol-targeting, risk parity, mean-variance, turnover blending, the
  bounded-weight concentration cap.
- `allocation`: the central two-tier risk + dynamic capital-allocation "pod book"
  (`allocate`) — per-pod drawdown stop-out (with `relock` replacement), Sharpe-keyed +
  de-correlated capital, optional F4 capacity upper-bound scale (`apply_capacity_bounds`),
  per-pod + firm-gross caps. See `docs/architecture/citadel-pod-book.md`.
- `factor_risk`: factor/beta neutralization (`beta_hedge`) — keep the idiosyncratic return —
  plus the factor exposure *budget* cap (`factor_budget_cap` / `factor_budget`): bound
  ``|B'w|`` per factor instead of fully neutralizing.

The wider optimizer zoo (HRP, min-variance, max-diversification, risk-budget, the
bounded-regression alpha blend, Black-Litterman, Kelly, Garleanu-Pedersen dynamic trading,
timing-luck, robust/CVaR optimizers) had 0 src callers beyond this package's own re-exports
and moved to `research/portfolio_lab/` (qs-6yyk.15).
"""

from quant.portfolio.allocation import (
    AllocationResult,
    PodRiskLimits,
    allocate,
    apply_capacity_bounds,
    cap_gross,
    correlation_penalty,
    erc_from_cov,
    erc_weights,
    gross_exposure,
    net_exposure,
    pod_stopout,
    rolling_sharpe_weights,
)
from quant.portfolio.attribution import (
    MarginalContribution,
    candidate_marginal_contributions,
    marginal_contribution,
    marginal_contribution_report,
    marginal_contribution_summary,
)
from quant.portfolio.construction import (
    cap_weights,
    diversification_ratio,
    effective_number_of_bets,
    mean_variance,
    risk_contributions,
    risk_parity,
    turnover_blend,
    vol_target,
)
from quant.portfolio.covariance import (
    factor_model_covariance,
    ledoit_wolf_cov,
    portfolio_vol,
    sample_cov,
)
from quant.portfolio.factor_risk import (
    FactorExposure,
    FactorRiskDecomposition,
    FactorRiskModel,
    beta_hedge,
    factor_budget,
    factor_budget_cap,
    factor_exposures,
    factor_neutralize,
    factor_risk_decomposition,
    fit_factor_risk_model,
    rolling_beta,
)
from quant.portfolio.risk_metrics import expected_shortfall, value_at_risk
from quant.portfolio.sizing import LotAllocation, lot_allocate

__all__ = [
    "AllocationResult",
    "FactorExposure",
    "FactorRiskDecomposition",
    "FactorRiskModel",
    "LotAllocation",
    "MarginalContribution",
    "PodRiskLimits",
    "allocate",
    "apply_capacity_bounds",
    "beta_hedge",
    "candidate_marginal_contributions",
    "cap_gross",
    "cap_weights",
    "correlation_penalty",
    "diversification_ratio",
    "effective_number_of_bets",
    "erc_from_cov",
    "erc_weights",
    "expected_shortfall",
    "factor_budget",
    "factor_budget_cap",
    "factor_exposures",
    "factor_model_covariance",
    "factor_neutralize",
    "factor_risk_decomposition",
    "fit_factor_risk_model",
    "gross_exposure",
    "ledoit_wolf_cov",
    "lot_allocate",
    "marginal_contribution",
    "marginal_contribution_report",
    "marginal_contribution_summary",
    "mean_variance",
    "net_exposure",
    "pod_stopout",
    "portfolio_vol",
    "risk_contributions",
    "risk_parity",
    "rolling_beta",
    "rolling_sharpe_weights",
    "sample_cov",
    "turnover_blend",
    "value_at_risk",
    "vol_target",
]
