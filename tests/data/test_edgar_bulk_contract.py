"""The us.edgar_fundamentals data contract: declared in the catalog, and a
synthetic bulk-parsed sample validates green against its own declaration."""

from __future__ import annotations

import pandas as pd

from quant.data.contract import load_catalog, validate_contract
from quant.data.fundamentals.bulk import parse_quarter
from quant.data.quality import Severity


def _sample(n_filers: int = 10_500) -> pd.DataFrame:
    """A synthetic quarter at realistic scale (~5 facts x ~10k filers), so the
    contract's honest per-quarter min_rows floor is exercised, not waived."""
    sub = pd.DataFrame(
        [
            {"adsh": f"{cik:010d}-24-000001", "cik": cik, "form": "10-Q", "filed": 20240501}
            for cik in range(1, n_filers + 1)
        ]
    )
    facts = [
        ("NetIncomeLoss", 1, 5.0),
        ("Revenues", 1, 100.0),
        ("EarningsPerShareDiluted", 1, 0.5),
        ("Assets", 0, 1000.0),
        ("StockholdersEquity", 0, 400.0),
    ]
    num = pd.DataFrame(
        [
            {
                "adsh": f"{cik:010d}-24-000001",
                "tag": tag,
                "version": "us-gaap/2024",
                "coreg": None,
                "ddate": 20240331,
                "qtrs": qtrs,
                "uom": "USD",
                "value": v,
            }
            for cik in range(1, n_filers + 1)
            for tag, qtrs, v in facts
        ]
    )
    return parse_quarter(sub, num)


def test_contract_is_in_catalog_and_declares_pit() -> None:
    catalog = load_catalog()
    c = catalog["us.edgar_fundamentals"]
    assert c.pit is True  # filed date is the vintage key — the whole point
    assert c.stage == "raw"
    assert c.cadence == "event"
    assert "filed" in c.grain


def test_bulk_sample_validates_against_contract() -> None:
    c = load_catalog()["us.edgar_fundamentals"]
    verdict = validate_contract(
        c,
        _sample(),
        asof=pd.Timestamp("2024-06-01", tz="UTC"),
        check_coverage_start=False,  # one synthetic quarter, not the whole archive
    )
    fails = [ck for ck in verdict.checks if ck.severity is Severity.FAIL]
    assert not fails, fails
    schema = next(ck for ck in verdict.checks if ck.name == "schema")
    assert schema.severity is Severity.OK  # exact dtype kinds, no drift
