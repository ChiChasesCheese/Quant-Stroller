"""Market-configured F1 exposures — the yaml ``risk:`` block -> :func:`style_exposures` bridge.

Every F1 window is a *market* property, not a universal constant: crypto trades 365 days a
year so its "12-1 momentum" spans ~365/30 bars, A-shares ≈243 trading days, US/FX 252. Those
parameters live in the ``risk:`` block of ``config/markets/<market>.yaml`` (next to the
market's calendar/fees/structure, per the "don't hardcode market rules" convention) and
:func:`market_exposures` reads them so callers name the market once instead of re-deriving
windows. A market yaml without a ``risk:`` block falls back to the historical
:func:`style_exposures` defaults, byte-for-byte (backward compatible).
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from quant.config import market_config
from quant.risk.exposures import style_exposures

# The historical style_exposures defaults — the fallback when a market yaml has no risk block.
_DEFAULT_WINDOWS: dict[str, int] = {
    "mom_lookback": 252,
    "mom_gap": 21,
    "reversal_window": 21,
    "vol_window": 60,
    "beta_window": 252,
    "liquidity_window": 60,
}
DEFAULT_MIN_NAMES = 20


def risk_config(market: str) -> dict[str, Any]:
    """The ``risk:`` block of the market yaml (``{}`` when absent).

    Raises exactly what :func:`quant.config.market_config` raises for an unknown market
    (``FileNotFoundError`` — no yaml, no market).
    """
    return dict(market_config(market).get("risk") or {})


def market_exposures(
    market: str,
    close: pd.DataFrame,
    *,
    volume: pd.DataFrame | None = None,
) -> dict[str, pd.DataFrame]:
    """Build the F1 style exposures with the named market's configured windows.

    Args:
        market: market prefix (``us.stock`` / ``crypto.spot`` / ...), resolved via
            :func:`market_config` to ``config/markets/<market>.yaml``.
        close: ``(dates x names)`` adjusted close panel.
        volume: optional ``(dates x names)`` share volume; enables the ``liquidity`` factor.

    Returns:
        ``{factor: (dates x names)}`` exposures, restricted to the yaml ``style_factors``
        list when present (plus the ``market`` intercept when ``market_intercept`` is on).
    """
    cfg = risk_config(market)

    def window(key: str) -> int:
        return int(cfg.get(key, _DEFAULT_WINDOWS[key]))

    intercept = bool(cfg.get("market_intercept", False))
    exposures = style_exposures(
        close,
        volume=volume,
        mom_lookback=window("mom_lookback"),
        mom_gap=window("mom_gap"),
        reversal_window=window("reversal_window"),
        vol_window=window("vol_window"),
        beta_window=window("beta_window"),
        liquidity_window=window("liquidity_window"),
        market_intercept=intercept,
    )
    wanted = cfg.get("style_factors")
    if wanted is not None:
        keep = {str(f) for f in wanted} | ({"market"} if intercept else set())
        exposures = {name: panel for name, panel in exposures.items() if name in keep}
    return exposures
