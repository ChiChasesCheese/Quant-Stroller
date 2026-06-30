"""Garleanu-Pedersen dynamic trading with transaction costs (Journal of Finance, 2013).

Two principles, both closed-form: **aim in front of the target** and **trade partially
toward the aim**. The principled, cost-aware cousin of
:func:`quant.portfolio.construction.turnover_blend` (a fixed-``lam`` EMA on held weights):

- :func:`gp_trade_rate` — the fraction of the gap to the aim closed each period, *derived*
  from the cost/risk/discount trade-off rather than picked by hand (Proposition 2, eq. 9).
- :func:`gp_aim_scale` — the aim is the Markowitz target with each signal scaled by its own
  alpha-decay: persistent signals keep more weight, fast mean-reverting ones less, because
  the benefit of trading toward a signal that will soon vanish does not repay the cost
  (Proposition 4, eq. 15).
- :func:`gp_position_path` — apply the recursion ``x_t = (1-rate)·x_{t-1} + rate·aim_t`` to
  a stream of Markowitz targets (Proposition 2, eq. 10), starting from a flat book.

The scalar results assume the cost matrix is proportional to risk (``Lambda = lam·Sigma``),
the case the paper solves in closed form. Verified against the paper's worked example
(``gamma=0.5, lam=2, rho=0.05``).
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def _gp_a(gamma: float, lam: float, rho: float) -> float:
    """The scalar ``a`` of Proposition 2 eq. 9 (the un-normalized trade-rate coefficient)."""
    s = gamma + lam * rho
    return float((-s + np.sqrt(s * s + 4.0 * gamma * lam * (1.0 - rho))) / (2.0 * (1.0 - rho)))


def gp_trade_rate(gamma: float, lam: float, rho: float) -> float:
    """Optimal proportional trading rate ``a/lam`` (Garleanu-Pedersen Prop. 2, eq. 9).

    The fraction of the distance to the aim portfolio to close each period. ``gamma`` is risk
    aversion, ``lam`` the transaction-cost coefficient (``Lambda = lam·Sigma``), ``rho`` the
    per-period discount rate. The rate is always in ``(0, 1)``: it falls as costs ``lam`` rise
    (trade more slowly) and rises with risk aversion ``gamma`` (stay closer to target);
    frictionless (``lam -> 0``) drives it to 1 (jump straight to the Markowitz portfolio)."""
    return float(_gp_a(gamma, lam, rho) / lam)


def gp_aim_scale(phi: float, gamma: float, lam: float, rho: float) -> float:
    """Alpha-decay weight applied to a signal in the aim portfolio (Prop. 4, eq. 15).

    ``scale = 1 / (1 + phi·a/gamma)`` where ``phi`` is the signal's mean-reversion (alpha
    decay) speed and ``a`` the Proposition-2 coefficient. A permanent signal (``phi=0``) keeps
    full weight; faster-decaying signals are scaled down, so the investor trades more
    aggressively on persistent signals than on fleeting ones."""
    a = _gp_a(gamma, lam, rho)
    return float(1.0 / (1.0 + phi * a / gamma))


def gp_position_path(
    markowitz: pd.DataFrame,
    *,
    gamma: float,
    lam: float,
    rho: float,
    decay: pd.Series | None = None,
) -> pd.DataFrame:
    """Trade partially toward the (alpha-decay-scaled) aim each period (Prop. 2, eq. 10).

    ``markowitz`` is the stream of frictionless target weights ``(dates x assets)``. The aim is
    that target with each column scaled by :func:`gp_aim_scale` when a per-asset ``decay``
    (mean-reversion speed) is supplied, else the target itself. Starting from a flat book, the
    held weights follow ``x_t = (1 - rate)·x_{t-1} + rate·aim_t`` with ``rate`` from
    :func:`gp_trade_rate`. Causal: ``x_t`` uses only the aim through ``t`` and the prior book."""
    rate = gp_trade_rate(gamma, lam, rho)
    aim = markowitz
    if decay is not None:
        a = _gp_a(gamma, lam, rho)
        scales = 1.0 / (1.0 + decay.reindex(markowitz.columns).fillna(0.0) * a / gamma)
        aim = markowitz.mul(scales, axis=1)
    aim_vals = aim.fillna(0.0).to_numpy(dtype=float)
    out = np.empty_like(aim_vals)
    prev = np.zeros(aim_vals.shape[1], dtype=float)
    for i in range(aim_vals.shape[0]):
        prev = (1.0 - rate) * prev + rate * aim_vals[i]
        out[i] = prev
    return pd.DataFrame(out, index=markowitz.index, columns=markowitz.columns)
