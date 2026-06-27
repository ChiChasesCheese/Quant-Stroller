from __future__ import annotations

import pytest

from quant.data import registry


def test_register_and_lookup() -> None:
    registry.clear()
    sentinel = object()
    registry.register("us.stock", "fundamentals", lambda: sentinel)
    assert registry.source_for("us.stock", "fundamentals") is sentinel


def test_unknown_raises() -> None:
    registry.clear()
    with pytest.raises(KeyError):
        registry.source_for("us.stock", "bars")
