"""Drawdown guard — a circuit breaker that de-risks when a strategy is underwater.

Complements vol targeting (`portfolio.construction.vol_target`): vol targeting reacts to
VOLATILITY (shrinks the book when realized vol spikes), but a slow grinding loss at normal
vol slips past it. The drawdown guard reacts to LOSSES — when the strategy's drawdown from
its running peak breaches a threshold, it stands aside (scale -> 0) until the drawdown
recovers, capping the downside. This is freqtrade's MaxDrawdown protection as a continuous,
causal exposure multiplier; the two overlays compose (multiply their scales).

Causal: the scale applied on day t is decided from the drawdown observed through t-1 (a
return printed on day t cannot move day t's exposure)."""

from __future__ import annotations

import pandas as pd


def drawdown_series(returns: pd.Series) -> pd.Series:
    """Drawdown from the running peak of the compounded equity curve (<= 0)."""
    equity = (1.0 + returns.fillna(0.0)).cumprod()
    return equity / equity.cummax() - 1.0


def drawdown_guard(returns: pd.Series, *, threshold: float = 0.20) -> pd.Series:
    """Causal exposure multiplier (1.0 invested / 0.0 stood-aside): 0 once the strategy's
    drawdown breaches `threshold`, back to 1 when it recovers above it. Decision uses the
    underlying strategy's own drawdown observed through the prior bar."""
    if threshold <= 0:
        raise ValueError("threshold must be positive (e.g. 0.20 for a 20% drawdown cap)")
    within = (drawdown_series(returns) > -threshold).astype(float)
    return within.shift(1).fillna(1.0)


def apply_drawdown_guard(returns: pd.Series, *, threshold: float = 0.20) -> pd.Series:
    """The guarded return stream: `returns` scaled by its causal drawdown guard."""
    return returns * drawdown_guard(returns, threshold=threshold)
