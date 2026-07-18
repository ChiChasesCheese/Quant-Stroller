"""probe coverage report — offline snapshot path."""

from __future__ import annotations

from quant.data.openbb.probe import coverage_report


def test_coverage_report_from_snapshot() -> None:
    snap = {"providers": {"yfinance": ["equity.price.historical"], "fred": ["economy"]}}
    out = coverage_report(snapshot=snap)
    assert out["source"] == "snapshot"
    assert out["n_providers"] == 2
    assert "fred" in out["providers"]
