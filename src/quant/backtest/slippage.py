"""Intraday slippage / transaction-cost panel.

Intraday cost is dominated by crossing the bid-ask spread, which ``costs.py``
already estimates from each bar's high/low (Corwin-Schultz) plus square-root
market impact from bar dollar-volume. This module just wires those at *bar*
resolution with intraday-appropriate rolling windows (in bars, not days) and a
configurable slippage floor, producing a per-(bar, asset) one-way cost in bps
suitable as the ``fee_bps`` panel for ``run_experiment``.

Intraday backtests that ignore the spread look spectacular and are fiction; this
is the honest cost wall that the intraday discipline (Phase 2) is built around."""

from __future__ import annotations

import pandas as pd

from quant.backtest.costs import corwin_schultz_spread_bps, sqrt_impact_bps


def intraday_cost_bps(
    bundle: dict[str, pd.DataFrame],
    *,
    aum: float = 1e6,
    slippage_floor_bps: float = 2.0,
    spread_window: int = 20,
    adv_window: int = 60,
    impact_coef: float = 0.1,
) -> pd.DataFrame:
    """Per-(bar, asset) one-way cost in bps for an intraday ``bundle``.

    The bundle must carry ``high``/``low``/``close``/``volume`` panels (date x asset).
    Reuses :func:`quant.backtest.costs.realistic_cost_bps` (half-spread + sqrt impact)
    with bar-scale windows, then floors at ``slippage_floor_bps`` to encode a minimum
    crossing cost / latency penalty the estimator can't see."""
    missing = [k for k in ("high", "low", "close", "volume") if k not in bundle]
    if missing:
        raise ValueError(f"intraday_cost_bps needs panels {missing} in the bundle")

    spread = corwin_schultz_spread_bps(
        bundle["high"], bundle["low"], window=spread_window, min_bps=slippage_floor_bps
    )
    impact = sqrt_impact_bps(
        bundle["close"], bundle["volume"], aum=aum, adv_window=adv_window, coef=impact_coef
    ).fillna(0.0)
    return (spread + impact).clip(lower=slippage_floor_bps)
