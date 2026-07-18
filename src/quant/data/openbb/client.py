"""Lazy OpenBB import boundary (optional ``[openbb]`` extra)."""

from __future__ import annotations

from importlib import import_module
from typing import Any


class OpenBBUnavailableError(RuntimeError):
    """Raised when the optional ``openbb`` package is not installed.

    Mirrors :class:`quant.data.sources.raw_src.RawUnavailableError`: fail loud
    instead of silently skipping or inventing a parallel fetch path.
    """


class ProviderCredentialError(RuntimeError):
    """Raised when an OpenBB provider call fails for missing/invalid credentials."""


def require_openbb() -> Any:
    """Return the ``obb`` root object, or raise :class:`OpenBBUnavailableError`."""
    try:
        mod = import_module("openbb")
    except ImportError as exc:
        raise OpenBBUnavailableError(
            "OpenBB is not installed in this environment. Install it in an "
            "isolated venv (conflicts with [app]/prefect websockets): "
            "`uv venv .venv-openbb && uv pip install --python .venv-openbb openbb`. "
            "See docs/deep/openbb-integration.md."
        ) from exc
    obb = getattr(mod, "obb", None)
    if obb is None:
        raise OpenBBUnavailableError(
            "openbb package imported but has no `obb` attribute; "
            "check the installed OpenBB version."
        )
    return obb
