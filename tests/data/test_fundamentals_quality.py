from __future__ import annotations

import numpy as np
import pandas as pd

from quant.data.fundamentals.pit import as_of_panel
from quant.data.fundamentals.quality import audit_fundamentals
from quant.data.quality import Severity


def _rec(ticker, end, filed, val) -> dict:  # type: ignore[no-untyped-def]
    return {
        "ticker": ticker,
        "cik": "1",
        "concept": "Assets",
        "period_start": pd.NaT,
        "period_end": pd.Timestamp(end, tz="UTC"),
        "filed_date": pd.Timestamp(filed, tz="UTC"),
        "value": float(val),
        "form": "10-Q",
        "unit": "USD",
    }


def test_clean_records_pass() -> None:
    recs = pd.DataFrame([_rec("AAA", "2024-03-31", "2024-05-01", 110)])
    dates = pd.to_datetime(["2024-05-01", "2024-06-01"]).tz_localize("UTC")
    panel = as_of_panel(recs, dates, "Assets")
    res = audit_fundamentals(recs, panel=panel, dates=dates)
    assert all(g.severity is not Severity.FAIL for g in res)


def test_pit_violation_fails() -> None:
    recs = pd.DataFrame([_rec("AAA", "2024-03-31", "2024-05-01", 110)])
    dates = pd.to_datetime(["2024-04-30", "2024-05-01"]).tz_localize("UTC")
    panel = as_of_panel(recs, dates, "Assets").copy()
    panel.loc["2024-04-30", "AAA"] = 110.0  # inject a value before it was filed
    res = audit_fundamentals(recs, panel=panel, dates=dates)
    assert any(g.name == "pit_integrity" and g.severity is Severity.FAIL for g in res)


def test_nonfinite_value_fails() -> None:
    recs = pd.DataFrame([_rec("AAA", "2024-03-31", "2024-05-01", np.inf)])
    res = audit_fundamentals(recs)
    assert any(g.name == "finite_values" and g.severity is Severity.FAIL for g in res)
