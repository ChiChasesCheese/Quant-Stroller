"""qs-v6mg: the fundamental block must actually reach the catalog, and reach it honestly.

The catalog's nine pre-existing origins are all price-volume, so this source is the only way
a campaign can ask it for a Value or Accruals exposure. Two things therefore have to hold and
are pinned here: the rows show up at all, and they do not overclaim.
"""

from __future__ import annotations

from quant.alpha.catalog import build_entries, fundamental_cn_entries
from quant.alpha.fundamental_cn_specs import all_specs


def test_every_fundamental_spec_becomes_a_catalog_row() -> None:
    entries = fundamental_cn_entries()
    assert len(entries) == len(all_specs())
    assert len({e.id for e in entries}) == len(entries), "ids must be unique"
    assert all(e.id.startswith("fund_cn_") for e in entries)


def test_the_block_survives_a_host_without_the_alpha_extras() -> None:
    """The price-volume loaders need ``--extra alphas`` and are skipped without it. The
    fundamental specs are pure definitions, so they must enumerate anywhere — the catalog
    stores definitions, not values, and only the VALUES need jqdata."""
    entries, _ = build_entries()
    fund = [e for e in entries if e.origin == "fundamental_cn"]
    assert len(fund) == len(all_specs())


def test_rows_do_not_overclaim_market_coverage() -> None:
    """The definitions are generic but the implementation binds to jqdata statement fields.
    Tagging these rows us.stock would put an unearned market on 73 entries and invite a
    campaign to select them for a market where they have never been computed."""
    for e in fundamental_cn_entries():
        assert e.markets == ("cn.stock",)


def test_every_row_carries_attribution_and_a_formula() -> None:
    """A catalog row without provenance cannot be published or audited later."""
    for e in fundamental_cn_entries():
        assert e.formula, f"{e.id} has no formula"
        assert e.source and ("JKP" in e.source or "ours" in e.source)
        assert e.license


def test_families_are_cluster_scoped_not_one_giant_bucket() -> None:
    """Family is what the ledger groups multiple-testing history by. Dumping all 73 into one
    family would make every future fundamental run inherit the whole block's trial history —
    the accumulation effect that took tabat_cn's effective trials from 154 to 2310."""
    families = {e.family for e in fundamental_cn_entries()}
    assert len(families) >= 8, f"expected one family per cluster, got {families}"
    assert all(f.startswith("fundamental_") for f in families)
