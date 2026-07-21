"""HTB / securities lending DataProvider seam — PIT panel (qs-1yp.12)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.providers import LendingProvider, resolve_bundle
from quant.data.lending import borrow_cost_bps, pit_lending_panel


def _dates(*days: str) -> pd.DatetimeIndex:
    return pd.to_datetime(list(days)).tz_localize("UTC")


def test_pit_lending_invisible_before_asof() -> None:
    events = pd.DataFrame(
        {
            "symbol": ["AAA", "AAA"],
            "asof_date": pd.to_datetime(["2024-01-15", "2024-02-01"]).tz_localize("UTC"),
            "borrow_fee_bps": [200.0, 350.0],
        }
    )
    dates = _dates("2024-01-14", "2024-01-15", "2024-01-31", "2024-02-02")
    panel = pit_lending_panel(events, dates, value_col="borrow_fee_bps")
    assert np.isnan(panel.loc["2024-01-14", "AAA"])
    assert panel.loc["2024-01-15", "AAA"] == 200.0
    assert panel.loc["2024-01-31", "AAA"] == 200.0
    assert panel.loc["2024-02-02", "AAA"] == 350.0


def test_lending_provider_panels() -> None:
    events = pd.DataFrame(
        {
            "symbol": ["AAA"],
            "asof_date": pd.to_datetime(["2024-01-15"]).tz_localize("UTC"),
            "borrow_fee_bps": [100.0],
            "utilization": [0.8],
        }
    )
    dates = _dates("2024-01-15")
    out = LendingProvider(events=events, dates=dates).panels("us.stock")
    assert "borrow_fee_bps" in out
    assert "utilization" in out
    assert out["borrow_fee_bps"].loc["2024-01-15", "AAA"] == 100.0


def test_resolve_bundle_includes_lending() -> None:
    events = pd.DataFrame(
        {
            "symbol": ["AAA"],
            "asof_date": pd.to_datetime(["2024-01-15"]).tz_localize("UTC"),
            "borrow_fee_bps": [50.0],
        }
    )
    dates = _dates("2024-01-15")

    class _OHLCV:
        provides = ("ohlcv",)

        def panels(self, market: str, **kwargs: object) -> dict[str, pd.DataFrame]:
            return {"close": pd.DataFrame({"AAA": [1.0]}, index=dates)}

    bundle = resolve_bundle(
        ("ohlcv", "lending"),
        "us.stock",
        [_OHLCV(), LendingProvider(events=events, dates=dates)],
    )
    assert "borrow_fee_bps" in bundle
    assert "close" in bundle


def test_borrow_cost_skips_when_missing() -> None:
    assert borrow_cost_bps(None) is None
    assert borrow_cost_bps(pd.DataFrame()) is None
    panel = pd.DataFrame({"AAA": [100.0]}, index=_dates("2024-01-15"))
    assert borrow_cost_bps(panel) is not None


def test_lending_provider_requires_events() -> None:
    with pytest.raises(ValueError, match="events"):
        LendingProvider().panels("us.stock")
