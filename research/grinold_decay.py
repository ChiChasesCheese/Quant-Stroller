"""Alpha decay estimation — how fast a signal loses its predictive edge.

A trading signal mean-reverts: today's value carries less and less information about the
future the longer you wait. Estimating that decay tells you the optimal holding period and —
crucially — feeds the Garleanu-Pedersen trader, whose :func:`quant.portfolio.dynamic_trading.gp_aim_scale`
weights each signal by its decay rate ``phi`` (persistent signals get more aim weight).

The estimator is the canonical Ornstein-Uhlenbeck / AR(1) half-life: regress the signal on its
own one-period lag to get the persistence ``rho``, then

- :func:`mean_reversion_speed` returns ``phi = -ln(rho)`` — the continuous per-period decay
  rate, exactly the input ``gp_aim_scale(phi=...)`` expects.
- :func:`half_life` returns ``ln(2) / phi`` — the number of periods for the signal to decay
  halfway.

Both are defined for a persistent signal (``0 < rho < 1``); a non-mean-reverting series
(``rho >= 1``, e.g. a random walk) or a constant one has no finite half-life (``inf``, speed 0).

Formerly ``quant.alpha.decay`` — moved out of ``src/`` in qs-6yyk.13 (0 src importers, only
consumer is ``research/grinold_pipeline_e2e.py``, no ledger family).
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from research.grinold_breadth import information_coefficient

_EPS = 1e-12


def _persistence(signal: pd.Series) -> float:
    """AR(1) slope ``rho`` from an OLS of the signal on its own one-period lag (NaN if undefined)."""
    s = signal.dropna().to_numpy(dtype=float)
    if s.size < 3:
        return float("nan")
    x, y = s[:-1], s[1:]
    xc = x - x.mean()
    denom = float(xc @ xc)
    if denom <= _EPS:  # constant (or near-constant) signal: no identifiable persistence
        return float("nan")
    return float((xc @ (y - y.mean())) / denom)


def mean_reversion_speed(signal: pd.Series) -> float:
    """Continuous decay rate ``phi = -ln(rho)`` of a signal (Garleanu-Pedersen's alpha decay).

    ``rho`` is the AR(1) persistence. A persistent signal (``0 < rho < 1``) returns a positive
    ``phi`` (smaller = slower decay = more persistent); a non-mean-reverting (``rho >= 1``),
    anti-persistent (``rho <= 0``), or constant signal returns ``0.0`` (no monotonic decay to
    speak of). Feed this straight into :func:`gp_aim_scale`."""
    rho = _persistence(signal)
    if not np.isfinite(rho) or rho <= 0.0 or rho >= 1.0:
        return 0.0
    return float(-np.log(rho))


def half_life(signal: pd.Series) -> float:
    """Half-life of the signal's decay, in periods: ``ln(2) / phi`` (``phi`` from
    :func:`mean_reversion_speed`).

    The number of periods for the signal to lose half its predictive value. A non-mean-reverting
    or constant signal has no finite half-life and returns ``inf``. Exactly consistent with the
    speed: ``half_life == ln(2) / mean_reversion_speed``."""
    phi = mean_reversion_speed(signal)
    return float(np.log(2.0) / phi) if phi > 0.0 else float("inf")


def ic_decay_profile(
    forecasts: pd.DataFrame,
    returns: pd.DataFrame,
    horizons: Sequence[int],
    *,
    method: str = "pearson",
) -> pd.Series:
    """Information coefficient as a function of holding horizon (the alpha's predictive decay).

    For each ``h`` in ``horizons``, the cross-sectional IC of the forecast at date ``t`` against
    the per-period return realized ``h`` steps later (:func:`information_coefficient` on the
    forecast vs the ``h``-shifted returns). The profile typically decays as ``h`` grows; where it
    falls off is the signal's natural holding horizon. Complements :func:`half_life` (the signal's
    own AR(1) persistence) by measuring decay against *returns*, not the signal's autocorrelation.

    ``forecasts`` and ``returns`` are ``(dates x names)`` panels on the same axes. Non-positive
    horizons are ignored; an empty ``horizons`` returns an empty Series. Returns a Series indexed
    by horizon."""
    profile: dict[int, float] = {}
    for h in horizons:
        if h <= 0:
            continue
        f = forecasts.iloc[:-h]
        r = returns.iloc[h:].set_axis(f.index)  # return h bars later, aligned to the forecast date
        profile[h] = information_coefficient(f, r, method=method)
    return pd.Series(profile, dtype=float)
