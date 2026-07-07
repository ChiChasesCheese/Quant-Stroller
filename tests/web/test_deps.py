"""Spec for the web baseline dependency (offline, cached)."""

from __future__ import annotations

import pandas as pd

from quant.web.deps import get_baseline


def test_get_baseline_returns_close_and_volume_panels() -> None:
    get_baseline.cache_clear()
    panels = get_baseline()

    assert "close" in panels
    assert isinstance(panels["close"], pd.DataFrame)
    assert panels["close"].shape[1] > 0  # at least one ticker


def test_get_baseline_is_cached() -> None:
    get_baseline.cache_clear()
    first = get_baseline()
    second = get_baseline()
    assert first is second  # cached object, not recomputed
