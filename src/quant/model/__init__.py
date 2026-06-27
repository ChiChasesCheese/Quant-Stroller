"""Cross-sectional model layer: combine feature panels into one score panel.

Out-of-sample, strictly causal signal combination. See :mod:`quant.model.combine`.
"""

from __future__ import annotations

from quant.model.combine import (
    equal_weight,
    ic_weight,
    ic_weights,
    rank_ic,
    rolling_ridge,
    rolling_ridge_betas,
)

__all__ = [
    "equal_weight",
    "ic_weight",
    "ic_weights",
    "rank_ic",
    "rolling_ridge",
    "rolling_ridge_betas",
]
