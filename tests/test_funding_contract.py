"""crypto.funding data contract: declared in the catalog, validates a real-shaped sample."""

from __future__ import annotations

import pandas as pd

from quant.data.contract import load_catalog, validate_contract
from quant.data.quality import Severity


def _sample() -> pd.DataFrame:
    times = pd.date_range("2020-01-01", periods=400, freq="8h", tz="UTC")
    return pd.DataFrame(
        {
            "symbol": "BTCUSDT",
            "funding_time": times,
            "funding_rate": 0.0001,
            "interval_hours": 8,
            "venue": "binance",
        }
    )


def test_crypto_funding_contract_is_in_catalog_with_interval_hours_and_venue() -> None:
    contract = load_catalog()["crypto.funding"]
    assert contract.grain == "symbol x funding_time"
    # interval_hours is load-bearing: 8h/4h/1h regimes mix — annualization must
    # scale per event, never hard-code 3x365. venue pins the history's exchange.
    assert "interval_hours" in contract.schema
    assert "venue" in contract.schema
    assert contract.pit is True
    assert contract.timezone == "UTC"


def test_synthetic_sample_matching_the_declaration_passes() -> None:
    contract = load_catalog()["crypto.funding"]
    # tz-aware asof (funding_time is tz-aware UTC); coverage_start is skipped because
    # today's validate_contract compares tz-naive — enforcement lands with qs-eeg (PR #227).
    verdict = validate_contract(
        contract,
        _sample(),
        asof=pd.Timestamp("2020-05-20", tz="UTC"),
        check_coverage_start=False,
    )
    assert verdict.verdict is Severity.OK, [c.message for c in verdict.checks]


def test_sample_missing_interval_hours_fails_schema() -> None:
    contract = load_catalog()["crypto.funding"]
    verdict = validate_contract(
        contract, _sample().drop(columns=["interval_hours"]), check_coverage_start=False
    )
    assert verdict.verdict is Severity.FAIL
