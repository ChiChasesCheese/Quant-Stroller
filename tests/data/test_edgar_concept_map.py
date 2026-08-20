"""qs-co3z: the extended us-gaap concept map behind the US fundamental factor block.

The map grew from 9 concepts (built for the earlier ROE/PEAD and net-share-issuance work)
to 40, because a factor block needs the whole statement rather than five headline numbers.

What actually breaks in this layer is aliasing, not arithmetic. US filers report the same
quantity under different tags, and the spelling drifts across eras — ASC 606 moved most
revenue to ``RevenueFromContractWithCustomer*``, and cost of sales splits between
``CostOfRevenue`` and ``CostOfGoodsAndServicesSold`` by filer. So the properties pinned here
are about the alias machinery: order is preference, a tag belongs to exactly one concept,
and share counts stay separated from money.
"""

from __future__ import annotations

import pandas as pd

from quant.data.fundamentals.bulk import (
    _SHARE_CONCEPTS,
    _TAG_LOOKUP,
    CONCEPT_TAGS,
    parse_quarter,
)


def test_no_tag_is_claimed_by_two_concepts() -> None:
    """A tag mapped twice would make a filing's value land in whichever concept happened to
    win, silently and differently per quarter."""
    seen: dict[str, str] = {}
    for concept, tags in CONCEPT_TAGS.items():
        for tag in tags:
            assert tag not in seen, f"{tag} claimed by both {seen[tag]} and {concept}"
            seen[tag] = concept


def test_alias_order_is_preference_order() -> None:
    """_TAG_LOOKUP carries the rank so parse_quarter can keep the most specific spelling when
    one filing reports several. Rank must follow declaration order."""
    for concept, tags in CONCEPT_TAGS.items():
        for rank, tag in enumerate(tags):
            assert _TAG_LOOKUP[tag] == (concept, rank)


def test_the_statement_is_actually_covered() -> None:
    """The point of the extension: a factor block needs balance sheet, income and cash flow.
    Spot-check one required concept from each so a future trim cannot quietly gut a cluster."""
    required = {
        "Assets",
        "Liabilities",
        "AssetsCurrent",
        "LiabilitiesCurrent",  # balance
        "Cash",
        "Inventory",
        "Receivables",
        "PPE",
        "RetainedEarnings",
        "Revenues",
        "CostOfRevenue",
        "OperatingIncome",
        "NetIncome",
        "IncomeTax",  # income
        "OperatingCashFlow",
        "InvestingCashFlow",
        "FinancingCashFlow",
        "CapEx",  # cash flow
    }
    missing = required - set(CONCEPT_TAGS)
    assert not missing, f"statement coverage regressed: {missing}"


def test_revenue_prefers_the_modern_spelling() -> None:
    """Post-ASC-606 filings report both ``Revenues`` and the contract-with-customer tag in
    some cases. Whichever we prefer must be stable, or the level shifts mid-sample and every
    growth factor built on it inherits a fake jump."""
    tags = CONCEPT_TAGS["Revenues"]
    assert tags[0] == "Revenues"
    assert "RevenueFromContractWithCustomerExcludingAssessedTax" in tags


def test_money_and_share_concepts_stay_separate() -> None:
    """Share counts carry uom 'shares'; everything else is USD. Mixing them would let a
    share count print as a dollar amount under the same tag."""
    for concept in _SHARE_CONCEPTS:
        assert concept in CONCEPT_TAGS
    money = set(CONCEPT_TAGS) - _SHARE_CONCEPTS
    assert "Assets" in money and "OperatingCashFlow" in money
    assert not (_SHARE_CONCEPTS & {"Assets", "Revenues", "OperatingCashFlow"})


def _sub(rows: list[tuple[str, str, str, int]]) -> pd.DataFrame:
    return pd.DataFrame([{"adsh": a, "cik": c, "form": f, "filed": d} for a, c, f, d in rows])


def _num(rows: list[dict]) -> pd.DataFrame:
    base = {"coreg": None, "segments": None, "uom": "USD", "qtrs": 0, "version": "us-gaap/2024"}
    return pd.DataFrame([{**base, **r} for r in rows])


def test_a_filing_reporting_two_aliases_keeps_the_preferred_one() -> None:
    """The behaviour the rank exists for, exercised end to end through parse_quarter."""
    sub = _sub([("0001", "0000320193", "10-Q", 20240501)])
    num = _num(
        [
            {"adsh": "0001", "tag": "CostOfRevenue", "ddate": 20240331, "value": 100.0},
            {
                "adsh": "0001",
                "tag": "CostOfGoodsAndServicesSold",
                "ddate": 20240331,
                "value": 999.0,
            },
        ]
    )
    rec = parse_quarter(sub, num)
    cost = rec[rec["concept"] == "CostOfRevenue"]
    assert len(cost) == 1
    assert float(cost["value"].iloc[0]) == 100.0, "the preferred alias must win"


def test_custom_extension_tags_are_ignored() -> None:
    """A filer's bespoke tag carries version == adsh. Admitting those would put
    incomparable, company-specific numbers into a cross-sectional factor."""
    sub = _sub([("0002", "0000789019", "10-K", 20240701)])
    num = _num(
        [
            {"adsh": "0002", "tag": "Assets", "ddate": 20240630, "value": 500.0, "version": "0002"},
        ]
    )
    rec = parse_quarter(sub, num)
    assert rec.empty
