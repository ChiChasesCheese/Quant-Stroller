"""Panel-level data audit — the default read path's hard gate (qs-m74 hard guarantee).

`ohlcv_panels` is the canonical research entry; until now `audit_bars` was a manual step
callers had to remember. `audit_panels` audits the wide (date x code) panels themselves —
most importantly the **phantom-move detector** that catches an unadjusted split leaking into
a supposedly adjusted panel (the WMT 3:1 / MO spinoff class) at read time.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.data.quality import DataQualityError, Severity, audit_panels


def _panel(values: dict[str, list[float]], n: int) -> pd.DataFrame:
    idx = pd.bdate_range("2024-01-02", periods=n, tz="UTC")
    return pd.DataFrame(values, index=idx)


def test_clean_panel_passes() -> None:
    close = _panel({f"S{i}": list(100 + np.arange(30) * 0.1) for i in range(6)}, 30)
    rep = audit_panels({"close": close})
    assert rep.ok
    rep.raise_if_failed()  # no raise


def test_phantom_split_move_is_flagged() -> None:
    """A -66% one-day move in an *adjusted* panel means an unadjusted split leaked in."""
    good = list(100 + np.arange(30) * 0.1)
    bad = good.copy()
    bad[15] = bad[14] / 3.0  # 3:1 split not adjusted -> phantom -66%
    close = _panel({"WMTLIKE": bad, **{f"S{i}": good for i in range(5)}}, 30)
    rep = audit_panels({"close": close})
    assert not rep.ok
    names = [c.name for c in rep.checks if c.severity is Severity.FAIL]
    assert "panel_phantom_move" in names
    with pytest.raises(DataQualityError):
        rep.raise_if_failed()


def test_nonpositive_and_all_nan_columns_flagged() -> None:
    good = list(100 + np.arange(30) * 0.1)
    neg = good.copy()
    neg[3] = -1.0
    close = _panel(
        {"NEG": neg, "DEAD": [float("nan")] * 30, **{f"S{i}": good for i in range(4)}}, 30
    )
    rep = audit_panels({"close": close})
    names = {c.name for c in rep.checks}
    assert "panel_nonpositive" in names and "panel_all_nan_columns" in names


def test_tiny_universe_warns_not_fails() -> None:
    close = _panel({"A": list(100 + np.arange(30) * 0.1)}, 30)
    rep = audit_panels({"close": close})
    sizes = [c for c in rep.checks if c.name == "panel_universe_size"]
    assert sizes and sizes[0].severity is Severity.WARN  # single name = selection-bias warning
