"""Fundamentals cross-source reconciliation — value agreement AND PIT-stamp agreement.

Fundamentals differ from prices in one decisive way: every fact carries a *disclosure timestamp*
(EDGAR ``filed``, FMP ``filingDate``). A vendor can report the right number against the wrong
filing date, which silently buys look-ahead — so the reconciler judges both axes, and a PIT
mismatch alone is enough to FAIL a symbol.
"""

from __future__ import annotations

import pandas as pd
import pytest

from quant.data.reconcile import reconcile_fundamentals


def _facts(revenue_2024q1: float = 100.0, filed_2024q1: str = "2024-04-25") -> pd.DataFrame:
    rows = [
        ("AAPL", "Revenues", "2023-12-31", "2024-01-25", 90.0),
        ("AAPL", "Revenues", "2024-03-31", filed_2024q1, revenue_2024q1),
        ("AAPL", "Revenues", "2024-06-30", "2024-07-25", 110.0),
        ("AAPL", "Revenues", "2024-09-30", "2024-10-25", 120.0),
        ("AAPL", "NetIncomeLoss", "2024-03-31", "2024-04-25", 20.0),
    ]
    df = pd.DataFrame(rows, columns=["ticker", "concept", "period_end", "filed_date", "value"])
    df["period_end"] = pd.to_datetime(df["period_end"], utc=True)
    df["filed_date"] = pd.to_datetime(df["filed_date"], utc=True)
    return df


def test_identical_sources_agree() -> None:
    pairs = reconcile_fundamentals(_facts(), _facts(), name="fmp")
    assert [p["symbol"] for p in pairs] == ["AAPL"]
    p = pairs[0]
    assert p["verdict"] == "ok"
    assert p["n_overlap"] == 5
    assert p["n_divergent"] == 0 and p["n_pit_divergent"] == 0


def test_value_divergence_is_flagged() -> None:
    """A 20% revenue gap on one quarter — the vendor-restatement / wrong-tag class."""
    pairs = reconcile_fundamentals(_facts(), _facts(revenue_2024q1=120.0), name="fmp")
    p = pairs[0]
    assert p["verdict"] == "fail"
    assert p["n_divergent"] == 1
    assert any("2024-03-31" in d for d in p["divergent_dates"])


def test_pit_stamp_divergence_fails_even_when_values_agree() -> None:
    """Right number, wrong filing date = free look-ahead. Values agree; this must still FAIL."""
    pairs = reconcile_fundamentals(_facts(), _facts(filed_2024q1="2024-03-30"), name="fmp")
    p = pairs[0]
    assert p["n_divergent"] == 0, "values are identical"
    assert p["n_pit_divergent"] == 1
    assert p["max_filed_lag_days"] >= 25
    assert p["verdict"] == "fail"


def test_tiny_rounding_and_restated_cents_stay_ok() -> None:
    """Vendors round to different precision — 0.1% must not flag."""
    pairs = reconcile_fundamentals(_facts(), _facts(revenue_2024q1=100.05), name="fmp")
    assert pairs[0]["verdict"] == "ok"


def test_no_overlap_is_skip_not_fail() -> None:
    other = _facts()
    other["ticker"] = "MSFT"
    pairs = reconcile_fundamentals(_facts(), other, name="fmp")
    assert {p["symbol"] for p in pairs} == {"AAPL"}
    assert pairs[0]["verdict"] == "skip" and pairs[0]["n_overlap"] == 0


@pytest.mark.parametrize("missing", ["ticker", "concept", "period_end", "filed_date", "value"])
def test_missing_column_fails_loud(missing: str) -> None:
    with pytest.raises(ValueError, match=missing):
        reconcile_fundamentals(_facts().drop(columns=[missing]), _facts())
