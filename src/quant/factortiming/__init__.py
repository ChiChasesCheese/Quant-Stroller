"""High-dimensional factor timing — reproduction of Lehnherr, Mehta & Nagel (2025).

`Optimal Factor Timing in a High-Dimensional Setting` (Financial Analysts Journal
81(2), 2025) reframes dynamic factor timing as a *static* mean-variance problem over
managed portfolios (factor x lagged-predictor cross-products), then disciplines the
high-dimensional estimate with three stacked shrinkages so it survives out of sample.

Pipeline:

    factor returns  ─┐
                     ├─► build_managed ─► run_factor_timing ─► TimingResult
    predictor panels ┘        (G, X)        (expanding OOS,
                                             λ by validation Sharpe)

- :mod:`quant.factortiming.managed` — managed-portfolio construction (``G = X·F``).
- :mod:`quant.factortiming.shrinkage` — the three layers (LW covariance, KNS weight
  shrinkage toward the static book, factor-rotation leverage rescale).
- :mod:`quant.factortiming.predictors` — causal, standardised predictor panels.
- :mod:`quant.factortiming.timing` — the expanding-window OOS evaluation harness.
"""

from quant.factortiming.allweather import (
    AllWeatherConfig,
    AllWeatherResult,
    diagnose_lambda,
    load_factor_library,
    market_of,
    run_allweather,
)
from quant.factortiming.managed import CONST_PREDICTOR, ManagedPortfolios, build_managed
from quant.factortiming.predictors import (
    build_default_predictors,
    factor_momentum,
    factor_volatility,
    zscore_expanding,
)
from quant.factortiming.shrinkage import (
    implied_factor_weights,
    kns_weights,
    ledoit_wolf_identity,
    rescale_rotation,
)
from quant.factortiming.timing import TimingConfig, TimingResult, run_factor_timing

__all__ = [
    "CONST_PREDICTOR",
    "AllWeatherConfig",
    "AllWeatherResult",
    "ManagedPortfolios",
    "TimingConfig",
    "TimingResult",
    "build_default_predictors",
    "build_managed",
    "diagnose_lambda",
    "factor_momentum",
    "factor_volatility",
    "implied_factor_weights",
    "kns_weights",
    "ledoit_wolf_identity",
    "load_factor_library",
    "market_of",
    "rescale_rotation",
    "run_allweather",
    "run_factor_timing",
    "zscore_expanding",
]
