"""Factor-catalog endpoint — the unified factor library (quant.alpha.catalog), offline.

Serves every factor from every loadable source (generator pool always; ta_cn public
zoos when the ``alphas`` extra is installed; web-scouted candidates when the JSON is
present), normalized into one tagged schema and joined with the committed
``research/ledger``. Every read is guarded: a missing ledger, candidates file, or
source extra degrades to fewer rows / a reported skip — never a 500.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from fastapi import APIRouter

from quant.alpha.catalog import build_entries, catalog_table
from quant.experiment.ledger import load_ledger
from quant.web.schemas import CatalogCounts, FactorCatalogResponse, Table
from quant.web.serialize import frame_to_table

router = APIRouter()

# Module-level so tests can point them at a tmp_path to exercise degraded states.
_LEDGER_ROOT = Path("research/ledger")
_CANDIDATES_PATH = Path("research/alpha2026_candidates.json")
_SEEDS_DIR = Path("research")  # alpha_seeds_*.json — later scout rounds
_QLIB_EXPRS_PATH = Path("research/qlib_expressions.json")
_VAULT_ROOT = Path("research/vault")  # mined-factor objects (host-dependent, may be absent)


@router.get("/factor-catalog", response_model=FactorCatalogResponse)
def factor_catalog_report() -> FactorCatalogResponse:
    """The full factor library: normalized entries + tags + honest gate status."""
    try:
        ledger = load_ledger(_LEDGER_ROOT)
    except Exception:
        ledger = pd.DataFrame()
    seed_files = [_CANDIDATES_PATH, *sorted(_SEEDS_DIR.glob("alpha_seeds_*.json"))]
    entries, skipped = build_entries(
        candidates_path=seed_files,
        qlib_path=_QLIB_EXPRS_PATH,
        vault_root=_VAULT_ROOT,
        ledger=ledger,
    )
    table = catalog_table(entries, ledger)

    tested = int((table["status"] != "untested").sum())
    counts = CatalogCounts(
        total=len(table),
        tested=tested,
        untested=len(table) - tested,
        passes=int((table["status"] == "PASS").sum()),
        origins={k: int(v) for k, v in table["origin"].value_counts().items()},
    )
    return FactorCatalogResponse(
        table=Table.model_validate(frame_to_table(table)),
        counts=counts,
        skipped_sources=skipped,
    )
