"""OpenBB ODP facade — optional collection seam, never the warehouse SoT.

See ``docs/deep/openbb-integration.md``. Install with ``uv sync --extra openbb``.
"""

from __future__ import annotations

from quant.data.openbb.client import OpenBBUnavailableError, ProviderCredentialError, require_openbb

__all__ = [
    "OPENBB_YF_5M_DATASET",
    "YFINANCE_INTRADAY_MAX_LOOKBACK_DAYS",
    "OpenBBMacroSource",
    "OpenBBSource",
    "OpenBBUnavailableError",
    "ProviderCredentialError",
    "reconcile_catalog_openbb",
    "require_openbb",
]


def __getattr__(name: str) -> object:
    if name in {
        "OpenBBSource",
        "OPENBB_YF_5M_DATASET",
        "YFINANCE_INTRADAY_MAX_LOOKBACK_DAYS",
    }:
        from quant.data.openbb import source as _source

        return getattr(_source, name)
    if name == "OpenBBMacroSource":
        from quant.data.openbb.macro_src import OpenBBMacroSource

        return OpenBBMacroSource
    if name == "reconcile_catalog_openbb":
        from quant.data.openbb.macro_recon import reconcile_catalog_openbb

        return reconcile_catalog_openbb
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
