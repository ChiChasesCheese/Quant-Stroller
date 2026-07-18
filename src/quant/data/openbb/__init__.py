"""OpenBB ODP facade — optional collection seam, never the warehouse SoT.

See ``docs/deep/openbb-integration.md``. Install with ``uv sync --extra openbb``.
"""

from __future__ import annotations

from quant.data.openbb.client import OpenBBUnavailableError, ProviderCredentialError, require_openbb

__all__ = [
    "OpenBBSource",
    "OpenBBUnavailableError",
    "ProviderCredentialError",
    "require_openbb",
]


def __getattr__(name: str) -> object:
    if name == "OpenBBSource":
        from quant.data.openbb.source import OpenBBSource

        return OpenBBSource
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
