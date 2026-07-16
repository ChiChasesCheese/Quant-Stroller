"""All-weather portfolio layer: risk-balanced, vol-targeted sleeve assembly.

Composes existing pieces (risk parity from :mod:`quant.portfolio`, the timed
factor book from :mod:`quant.factortiming`) into one causal book, plus the
λ-stability monitor that tells you when the timing layer's shrinkage choice is
identified well enough to trust. See ``research/factor_timing_nagel/`` for the
study this grew out of."""

from quant.allweather.engine import (
    AllWeatherResult,
    all_weather_book,
    causal_risk_parity,
    lambda_flip_rate,
    vol_target_scale,
)

__all__ = [
    "AllWeatherResult",
    "all_weather_book",
    "causal_risk_parity",
    "lambda_flip_rate",
    "vol_target_scale",
]
