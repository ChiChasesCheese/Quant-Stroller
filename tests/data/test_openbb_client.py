"""OpenBB optional-extra boundary: fail loud when the package is missing."""

from __future__ import annotations

import sys
from typing import Any

import pytest


def test_require_openbb_raises_unavailable_when_package_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from quant.data.openbb.client import OpenBBUnavailableError, require_openbb

    monkeypatch.setitem(sys.modules, "openbb", None)
    # Force import path to miss even if somehow cached.
    import quant.data.openbb.client as client_mod

    def _boom(_name: str) -> Any:
        raise ImportError("No module named 'openbb'")

    monkeypatch.setattr(client_mod, "import_module", _boom)
    with pytest.raises(OpenBBUnavailableError, match="isolated venv"):
        require_openbb()


def test_openbb_unavailable_error_is_runtime_error() -> None:
    from quant.data.openbb.client import OpenBBUnavailableError

    assert issubclass(OpenBBUnavailableError, RuntimeError)
