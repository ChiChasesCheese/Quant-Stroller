"""Market-agnostic cross-sectional factors — write once, run on any UniversePanel's close."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.cross_section import low_vol_long


def test_low_vol_long_holds_the_calmest_long_only() -> None:
    idx = pd.date_range("2024-01-01", periods=40, freq="D", tz="UTC")
    a = 100 * (1.001 ** np.arange(40))  # steady drift -> low vol
    b = 100 * (1 + 0.05 * ((-1.0) ** np.arange(40)))  # zig-zag -> high vol
    close = pd.DataFrame({"A": a, "B": b}, index=idx)
    w = low_vol_long(close, lookback=10, frac=0.5)
    assert (w.to_numpy() >= 0).all()  # long-only, no shorts
    assert w.iloc[-1].sum() == pytest.approx(1.0)  # fully invested
    assert w.iloc[-1]["A"] > w.iloc[-1]["B"]  # the calm name is held over the volatile one
