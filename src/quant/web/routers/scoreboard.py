"""Scoreboard endpoint — stack-segmented ledger (alpha/overlay/book) + staged report + vault.

Reads the committed ``research/ledger`` (append-only experiment ledger) and
``research/vault`` (mined-factor / strategy artifact store), both offline, no network.
Every read is guarded: a missing directory, an empty ledger, or a corrupt artifact must
degrade to an empty structure and HTTP 200 — never a 500 — mirroring the Streamlit tab's
try/except tolerance. The ``stack`` column (alpha/overlay/book) travels untouched in
``scoreboard`` for the frontend to segment; this endpoint never collapses it into a single
pass count (CONTEXT.md / ADR-0001 — the 2026-07-07 scoreboard-conflation incident this
guards against)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from fastapi import APIRouter

from quant.experiment.ledger import load_ledger, readable_ledger
from quant.experiment.ledger import scoreboard as build_scoreboard
from quant.experiment.report import staged_alpha_report
from quant.reports import vault_equity_curves, vault_factor_table, vault_strategy_table
from quant.web.schemas import Counts, ScoreboardResponse, SeriesFrame, Table
from quant.web.serialize import frame_to_series, frame_to_table

router = APIRouter()

# Module-level so tests can point them at an empty tmp_path to exercise the empty-state path.
# qs-ldg: one seam decides canonical (outside the repo) → git snapshot (cloud) → legacy dir.
_LEDGER_ROOT = readable_ledger()
_VAULT_ROOT = Path("research/vault")

_EMPTY_TABLE = Table(columns=[], rows=[])
_EMPTY_SERIES = SeriesFrame(index=[], series={})


def _safe_ledger() -> pd.DataFrame:
    try:
        # Display seam (qs-e1nu.23): one unreadable parquet must not blank the whole console.
        # Safe precisely because nothing here charges a trial — the DSR charge is computed by
        # family_history, which reads the same seam WITHOUT this opt-in and raises instead.
        return load_ledger(_LEDGER_ROOT, tolerate_unreadable=True)
    except Exception:
        return pd.DataFrame()


def _safe_table(df: pd.DataFrame) -> Table:
    if df.empty:
        return _EMPTY_TABLE
    return Table.model_validate(frame_to_table(df))


@router.get("/scoreboard", response_model=ScoreboardResponse)
def scoreboard_report() -> ScoreboardResponse:
    """Stack-segmented scoreboard + staged report + vault overview, all guarded to empty."""
    ledger = _safe_ledger()

    if ledger.empty:
        board = pd.DataFrame()
        counts = Counts(runs=0, families=0, passes=0)
        staged_md = ""
    else:
        try:
            board = build_scoreboard(ledger)
        except Exception:
            board = pd.DataFrame()
        if board.empty:
            counts = Counts(runs=0, families=0, passes=0)
        else:
            counts = Counts(
                runs=int(pd.to_numeric(board["n_runs"], errors="coerce").fillna(0).sum()),
                families=len(board),
                passes=int((board["verdict"] == "PASS").sum()),
            )
        try:
            staged_md = staged_alpha_report(ledger)
        except Exception:
            staged_md = ""

    try:
        vault_factors = vault_factor_table(_VAULT_ROOT)
    except Exception:
        vault_factors = pd.DataFrame()
    try:
        vault_strategies = vault_strategy_table(_VAULT_ROOT)
    except Exception:
        vault_strategies = pd.DataFrame()
    try:
        curves = vault_equity_curves(_VAULT_ROOT)
    except Exception:
        curves = pd.DataFrame()

    return ScoreboardResponse(
        scoreboard=_safe_table(board),
        counts=counts,
        staged_report_md=staged_md,
        vault_factors=_safe_table(vault_factors),
        vault_strategies=_safe_table(vault_strategies),
        vault_curves=SeriesFrame.model_validate(frame_to_series(curves))
        if not curves.empty
        else _EMPTY_SERIES,
    )
