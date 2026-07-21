"""Portfolio construction + market-risk models + the Citadel-style pod book.

Pure, causal functions on (dates x tickers) return panels and (tickers x tickers)
covariance matrices. No look-ahead: every estimate at date t uses only data <= t.

- `covariance`: sample / Ledoit-Wolf shrinkage covariance, portfolio volatility.
- `construction`: vol-targeting, risk parity, mean-variance, turnover blending, the
  bounded-weight concentration cap + the bounded-regression alpha blend (static & rolling).
- `allocation`: the central two-tier risk + dynamic capital-allocation "pod book"
  (`allocate`) — per-pod drawdown stop-out (with `relock` replacement), Sharpe-keyed +
  de-correlated capital, optional F4 capacity upper-bound scale (`apply_capacity_bounds`),
  per-pod + firm-gross caps. See `docs/architecture/citadel-pod-book.md`.
- `factor_risk`: factor/beta neutralization (`beta_hedge`) — keep the idiosyncratic return —
  plus the factor exposure *budget* cap (`factor_budget_cap` / `factor_budget`): bound
  ``|B'w|`` per factor instead of fully neutralizing.
- `kelly`: growth-optimal (Kelly) leverage — `f* = Σ⁻¹μ`, fractional Kelly for drawdown
  control, and the achievable log-growth rate itself.
- `dynamic_trading`: Garleanu-Pedersen cost-aware trading — the derived trade rate, the
  alpha-decay aim scaling, and the "aim in front, trade partially" position recursion;
  plus the multi-asset matrix solution (Riccati trade-rate matrix + matrix aim operator).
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
from quant.portfolio.black_litterman import (
    BlackLittermanResult,
    black_litterman,
    implied_equilibrium_returns,
)
from quant.portfolio.construction import (
    bounded_max_sharpe,
    cap_weights,
    diversification_ratio,
    effective_number_of_bets,
    hierarchical_risk_parity,
    maximum_diversification,
    mean_variance,
    minimum_variance,
    risk_budget,
    risk_contributions,
    risk_parity,
    rolling_alpha_blend,
    turnover_blend,
    vol_target,
)
from quant.portfolio.covariance import (
    factor_model_covariance,
    ledoit_wolf_cov,
    portfolio_vol,
    sample_cov,
)
from quant.portfolio.dynamic_trading import (
    gp_aim_matrix,
    gp_aim_scale,
    gp_position_path,
    gp_position_path_matrix,
    gp_trade_matrix,
    gp_trade_rate,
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
from quant.portfolio.kelly import kelly_fraction, kelly_growth_rate, kelly_weights
from quant.portfolio.risk_metrics import expected_shortfall, value_at_risk
from quant.portfolio.sizing import LotAllocation, lot_allocate

__all__ = [
    "AllocationResult",
    "BlackLittermanResult",
    "FactorExposure",
    "FactorRiskDecomposition",
    "FactorRiskModel",
    "LotAllocation",
    "MarginalContribution",
    "PodRiskLimits",
    "allocate",
    "apply_capacity_bounds",
    "beta_hedge",
    "black_litterman",
    "bounded_max_sharpe",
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
    "gp_aim_matrix",
    "gp_aim_scale",
    "gp_position_path",
    "gp_position_path_matrix",
    "gp_trade_matrix",
    "gp_trade_rate",
    "gross_exposure",
    "hierarchical_risk_parity",
    "implied_equilibrium_returns",
    "kelly_fraction",
    "kelly_growth_rate",
    "kelly_weights",
    "ledoit_wolf_cov",
    "lot_allocate",
    "marginal_contribution",
    "marginal_contribution_report",
    "marginal_contribution_summary",
    "maximum_diversification",
    "mean_variance",
    "minimum_variance",
    "net_exposure",
    "pod_stopout",
    "portfolio_vol",
    "risk_budget",
    "risk_contributions",
    "risk_parity",
    "rolling_alpha_blend",
    "rolling_beta",
    "rolling_sharpe_weights",
    "sample_cov",
    "turnover_blend",
    "value_at_risk",
    "vol_target",
]
