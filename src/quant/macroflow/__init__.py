"""macroflow — global liquidity / fund-flow feature panel + lightweight ML predictability check.

Spec: ``docs/superpowers/specs/2026-08-23-macroflow-global-liquidity-ml-design.md``.

Pipeline (all causal, all PIT via the macro catalog's ``pub_lag_bdays``):

    quant.data.macro (store)  ──►  features.build_features  ──►  train.rolling_oos  ──►  report
                              └──►  targets.build_targets   ──┘

Standing prior (``project_macro_layer``): macro state is a cross-market *volatility* law, not
an equity-return timing signal. This module tests whether liquidity *flows* (changes) add
return-side predictability on top of that; the honest default outcome is that they do not.
"""

from quant.macroflow.features import FEATURE_IDS, build_features, load_levels
from quant.macroflow.targets import TARGET_IDS, build_targets
from quant.macroflow.train import TrainConfig, rolling_oos, run

__all__ = [
    "FEATURE_IDS",
    "TARGET_IDS",
    "TrainConfig",
    "build_features",
    "build_targets",
    "load_levels",
    "rolling_oos",
    "run",
]
