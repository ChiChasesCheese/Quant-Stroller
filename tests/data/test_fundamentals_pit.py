from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.data.fundamentals.pit import as_of_panel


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


def test_pit_integrity_value_invisible_before_filed() -> None:
    records = pd.DataFrame([_rec("AAA", "2024-03-31", "2024-05-01", 110)])
    dates = pd.to_datetime(["2024-04-30", "2024-05-01", "2024-06-01"]).tz_localize("UTC")
    panel = as_of_panel(records, dates, "Assets")
    assert np.isnan(panel.loc["2024-04-30", "AAA"])  # filed_date is 05-01 → invisible on 04-30
    assert panel.loc["2024-05-01", "AAA"] == 110.0
    assert panel.loc["2024-06-01", "AAA"] == 110.0  # forward-filled


def test_last_known_uses_most_recent_filing() -> None:
    records = pd.DataFrame(
        [
            _rec("AAA", "2023-12-31", "2024-02-01", 100),
            _rec("AAA", "2024-03-31", "2024-05-01", 110),
        ]
    )
    dates = pd.to_datetime(["2024-03-01", "2024-05-02"]).tz_localize("UTC")
    panel = as_of_panel(records, dates, "Assets")
    assert panel.loc["2024-03-01", "AAA"] == 100.0  # only the Feb filing known yet
    assert panel.loc["2024-05-02", "AAA"] == 110.0  # newer filing supersedes


def test_select_duration_keeps_annual_and_instant() -> None:
    from quant.data.fundamentals.pit import select_duration

    flow_q = {
        "ticker": "AAA",
        "cik": "1",
        "concept": "NetIncomeLoss",
        "period_start": pd.Timestamp("2024-01-01", tz="UTC"),
        "period_end": pd.Timestamp("2024-03-31", tz="UTC"),
        "filed_date": pd.Timestamp("2024-05-01", tz="UTC"),
        "value": 5.0,
        "form": "10-Q",
        "unit": "USD",
    }
    flow_annual = {**flow_q, "period_start": pd.Timestamp("2023-04-01", tz="UTC"), "value": 20.0}
    instant = {**flow_q, "concept": "Assets", "period_start": pd.NaT, "value": 100.0}
    out = select_duration(pd.DataFrame([flow_q, flow_annual, instant]), min_days=300, max_days=400)
    assert set(out["value"]) == {20.0, 100.0}  # annual flow + instant kept; quarterly dropped


def test_first_announced_keeps_earliest_filing() -> None:
    from quant.data.fundamentals.pit import first_announced

    recs = pd.DataFrame(
        [
            _rec("AAA", "2024-03-31", "2024-05-01", 110),  # first print (10-Q)
            _rec("AAA", "2024-03-31", "2024-10-31", 115),  # later restatement (10-K) — drop
        ]
    )
    out = first_announced(recs)
    assert len(out) == 1
    assert out["value"].iloc[0] == 110.0  # surprise lives in the first print
    assert str(out["filed_date"].iloc[0])[:10] == "2024-05-01"


def test_unknown_mode_raises() -> None:
    with pytest.raises(ValueError):
        as_of_panel(
            pd.DataFrame(columns=["ticker", "concept", "period_end", "filed_date", "value"]),
            pd.to_datetime(["2024-01-01"]).tz_localize("UTC"),
            "Assets",
            mode="future",
        )
