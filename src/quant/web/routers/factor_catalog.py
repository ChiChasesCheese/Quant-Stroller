"""Factor-catalog endpoint — the unified factor library (quant.alpha.catalog), offline.

Entities (generator pool, ta_cn/ta/tsfresh public zoos, scouted/qlib sources) are read
from the persisted ``research/catalog/`` snapshot when present (full coverage without
needing the ``alphas`` extra on *this* host — see ``research/export_catalog.py``),
falling back to a live build otherwise. Ledger-only families and the status/sharpe join
are always computed fresh against the committed ``research/ledger`` on every request —
never baked into the snapshot, so judgments can't go stale between snapshot refreshes.
Every read is guarded: a missing ledger, snapshot, or source extra degrades to fewer
rows / a reported skip — never a 500.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from fastapi import APIRouter

from quant.alpha.catalog import join_ledger_status, load_or_build_entries_table
from quant.experiment.ledger import candidate_rows, load_ledger, readable_ledger
from quant.web.schemas import CatalogCounts, FactorCatalogResponse, Table
from quant.web.serialize import frame_to_table

router = APIRouter()

# Module-level so tests can point them at a tmp_path to exercise degraded states.
# qs-ldg: one seam decides canonical (outside the repo) → git snapshot (cloud) → legacy dir.
_LEDGER_ROOT = readable_ledger()
_CATALOG_SNAPSHOT_ROOT = Path("research/catalog")  # export_catalog output, may be absent
_CANDIDATES_PATH = Path("research/alpha2026_candidates.json")
_SEEDS_DIR = Path("research")  # alpha_seeds_*.json — later scout rounds
_QLIB_EXPRS_PATH = Path("research/qlib_expressions.json")
_VAULT_ROOT = Path("research/vault")  # mined-factor objects (host-dependent, may be absent)


@router.get("/factor-catalog", response_model=FactorCatalogResponse)
def factor_catalog_report() -> FactorCatalogResponse:
    """The full factor library: normalized entries + tags + honest gate status."""
    try:
        # Display seam (qs-e1nu.23) — see quant.experiment.ledger.load_ledger.
        ledger = load_ledger(_LEDGER_ROOT, tolerate_unreadable=True)
    except Exception:
        ledger = pd.DataFrame()
    seed_files = [_CANDIDATES_PATH, *sorted(_SEEDS_DIR.glob("alpha_seeds_*.json"))]
    entities, skipped = load_or_build_entries_table(
        _CATALOG_SNAPSHOT_ROOT,
        candidates_path=seed_files,
        qlib_path=_QLIB_EXPRS_PATH,
        vault_root=_VAULT_ROOT,
        ledger=ledger,
    )
    # Inject the scoreboard's candidate rule (qs-e1nu.23) — quant.alpha sits below
    # quant.experiment in the .importlinter spine, so it cannot reach the rule itself, and
    # without it this page reports a PASS the /reports/scoreboard tab calls UNDECLARED.
    table = join_ledger_status(entities, ledger, candidates=candidate_rows(ledger))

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
