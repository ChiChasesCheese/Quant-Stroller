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

from collections.abc import Mapping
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
    shares_outstanding: pd.Series | Mapping[str, float] | None = None,
    sector_map: Mapping[str, str] | None = None,
    size_decile: bool | None = None,
    n_size_deciles: int | None = None,
) -> dict[str, pd.DataFrame]:
    """Build the F1 style exposures with the named market's configured windows.

    Args:
        market: market prefix (``us.stock`` / ``crypto.spot`` / ...), resolved via
            :func:`market_config` to ``config/markets/<market>.yaml``.
        close: ``(dates x names)`` adjusted close panel.
        volume: optional ``(dates x names)`` share volume; enables the ``liquidity`` factor.
        shares_outstanding: optional per-name share count (index/keys = ``close`` columns); when
            given, adds the ``size`` factor (z-scored ``ln(market cap)``) *and* its Barra companion
            ``nonlinear_size`` (the size-curvature factor). Source it via
            :func:`quant.data.reference.us_static_reference` for US.
        sector_map: optional ``{ticker: sector}`` map; when given, appends one-hot ``sector_<s>``
            industry exposures. Both are **additive** — a market's ``style_factors`` whitelist
            filters only the price/vol *spreads*, never ``size`` / ``market`` / ``sector_*``.
        size_decile: optional override for nonparametric size-decile dummies. ``None`` (default)
            reads ``risk.size_decile`` from the market yaml (absent → False). Only applies when
            ``shares_outstanding`` is given (needs ``size``). Opt-in cleaner for deep-tail
            micro-cap XS attribution; default off keeps byte-compat with prior reports.
        n_size_deciles: optional override for bucket count; ``None`` reads
            ``risk.n_size_deciles`` (absent → 10).

    Returns:
        ``{factor: (dates x names)}`` exposures: the market's configured style spreads, plus the
        ``market`` intercept when ``market_intercept`` is on, plus ``size`` when
        ``shares_outstanding`` is given and one ``sector_<s>`` panel per sector when ``sector_map``
        is given. Without the two optional args the output is byte-identical to before (backward
        compatible).
    """
    cfg = risk_config(market)

    def window(key: str) -> int:
        return int(cfg.get(key, _DEFAULT_WINDOWS[key]))

    intercept = bool(cfg.get("market_intercept", False))
    want_size = shares_outstanding is not None
    want_sector = sector_map is not None
    want_decile = bool(cfg.get("size_decile", False) if size_decile is None else size_decile)
    n_deciles = int(cfg.get("n_size_deciles", 10) if n_size_deciles is None else n_size_deciles)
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
        size=want_size,
        shares_outstanding=shares_outstanding,
        nonlinear_size=want_size,  # Barra's standard size companion; rides in whenever size does
        size_decile=want_size and want_decile,
        n_size_deciles=n_deciles,
        sector=want_sector,
        sector_map=sector_map,
    )
    wanted = cfg.get("style_factors")
    if wanted is not None:
        keep = {str(f) for f in wanted}

        def _keep(name: str) -> bool:
            # style whitelist gates only the price/vol spreads; level/data-driven factors ride along
            return (
                name in keep
                or (intercept and name == "market")
                or (want_size and name in ("size", "nonlinear_size"))
                or (want_size and want_decile and name.startswith("size_decile_"))
                or (want_sector and name.startswith("sector_"))
            )

        exposures = {name: panel for name, panel in exposures.items() if _keep(name)}
    return exposures
