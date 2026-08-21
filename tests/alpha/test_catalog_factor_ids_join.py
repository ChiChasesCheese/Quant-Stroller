"""qs-h5vb, seam B: ``join_ledger_status`` finds a factor's gate history by ``factor_ids``.

Measured on the live repo: 136 ledger families vs 6454 catalog keys intersect in 9 rows. The
ledger names runs by research family (``aj_pv_mom_norm``); the catalog names factors by
mechanism (``gen_mad_5``). Neither side is wrong — they are two vocabularies — so the join
needs a third thing both can agree on: the list of catalog ids a run was built from, which
seam A now writes into every ledger row.

Fixtures mirror ``test_alpha_catalog.py`` (``_entry`` + inline ledger frame → ``catalog_table``)
so these rows are produced and consumed by the same code path the web route and the docs hook
use. Expected values are literals from the fixture, never recomputed from the output.
"""

from __future__ import annotations

import pandas as pd

from quant.alpha.catalog import CatalogEntry, catalog_table


def _entry(id_: str, family: str) -> CatalogEntry:
    return CatalogEntry(
        id=id_,
        name=id_,
        family=family,
        origin="generator",
        formula="close.rank(axis=1)",
    )


def test_a_run_is_found_by_the_factor_it_was_built_from_not_by_family_spelling() -> None:
    """The exact shape of the 9-of-6454 gap: the ledger family spells nothing the catalog
    knows, yet the run declared ``factor_ids=["gen_mad_5"]``. The catalog row for
    ``gen_mad_5`` must pick up that run's verdict."""
    entries = [_entry("gen_mad_5", "mad_ratio")]
    ledger = pd.DataFrame(
        [
            {
                "exp_id": "x",
                "family": "aj_pv_mom_norm",  # no catalog key matches this spelling
                "verdict": "PASS",
                "sharpe": 0.9,
                "factor_ids": ["gen_mad_5"],
            }
        ]
    )

    row = catalog_table(entries, ledger).set_index("id").loc["gen_mad_5"]

    assert row["status"] == "PASS"
    assert row["sharpe"] == 0.9
    assert row["n_runs"] == 1


def test_legacy_rows_without_the_column_still_match_by_spelling() -> None:
    """Every ledger row written before seam A has no ``factor_ids`` column at all (not an
    empty list — the column is absent, and reads NULL under union_by_name). Those rows must
    keep matching exactly as they did: by family spelling. This is the guarantee that today's
    nine matches do not regress while the new path is added beside them."""
    entries = [_entry("gen_bollinger_z_20", "bollinger_z")]
    ledger = pd.DataFrame(
        [{"exp_id": "a", "family": "bollinger_z", "verdict": "REJECT", "sharpe": 0.3}]
    )
    assert "factor_ids" not in ledger.columns  # the legacy shape, stated not assumed

    row = catalog_table(entries, ledger).set_index("id").loc["gen_bollinger_z_20"]

    assert row["status"] == "REJECT"
    assert row["sharpe"] == 0.3
    assert row["n_runs"] == 1


def test_one_run_built_from_two_factors_reports_to_both_catalog_rows() -> None:
    """A synthesis run (qs-ijga) is one ledger row built from many factors. Each of those
    factors has been gated as part of that run and must say so — a join that only credited
    the first id would leave the rest reading ``untested`` for a search they were in."""
    entries = [_entry("gen_mad_5", "mad_ratio"), _entry("ta_rsi_14", "ta_momentum")]
    ledger = pd.DataFrame(
        [
            {
                "exp_id": "synth",
                "family": "synth_us_fundamental",
                "verdict": "PASS",
                "sharpe": 0.65,
                "factor_ids": ["gen_mad_5", "ta_rsi_14"],
            }
        ]
    )

    table = catalog_table(entries, ledger).set_index("id")

    assert table.loc["gen_mad_5", "status"] == "PASS"
    assert table.loc["ta_rsi_14", "status"] == "PASS"
    assert table.loc["gen_mad_5", "sharpe"] == 0.65
    assert table.loc["ta_rsi_14", "n_runs"] == 1


def test_factor_id_match_takes_the_best_run_not_the_first() -> None:
    """Two runs declared the same factor; the catalog must report the max-Sharpe one — the
    same rule ``_best_per_family`` applies to families, so the two indexes agree on what
    "the result" of a search means."""
    entries = [_entry("gen_mad_5", "mad_ratio")]
    ledger = pd.DataFrame(
        [
            {
                "exp_id": "r1",
                "family": "fam_a",
                "verdict": "REJECT",
                "sharpe": 0.2,
                "factor_ids": ["gen_mad_5"],
            },
            {
                "exp_id": "r2",
                "family": "fam_b",
                "verdict": "PASS",
                "sharpe": 0.8,
                "factor_ids": ["gen_mad_5"],
            },
        ]
    )

    row = catalog_table(entries, ledger).set_index("id").loc["gen_mad_5"]

    assert row["status"] == "PASS"
    assert row["sharpe"] == 0.8
    assert row["n_runs"] == 2
