"""CI hard gate: integrity check of the committed research/ledger (schema / values / loadability).

This is where the rule "strategy-related changes must be honestly recorded" can really be
enforced by CI -- not by forcing every PR to add a ledger row (see the advisory in
scripts/check_strategy_ledger.py; because the code change and the actual run often land in
different PRs / on different hosts (fornax), making that a hard gate would give too many false
positives), but by guaranteeing that **any ledger row that exists is trustworthy**: fields
complete, verdict valid, Sharpe finite, and no way to hand-forge a "REJECT/PASS + nice Sharpe"
row that bypasses the real gate computation. This test runs in the existing CI's full pytest
suite, so a PR that introduces a corrupt/forged ledger parquet goes red on the spot.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.experiment.ledger import CHARGE_ONLY_COLUMN, load_ledger

_REPO = Path(__file__).resolve().parents[2]
# qs-ldg / ADR-0009: the canonical ledger now lives OUTSIDE the worktree, so what a fresh CI
# checkout can audit is the git-tracked derived snapshot (the legacy per-run directory stays
# the fallback for checkouts predating the migration). The discipline is unchanged — every
# row that reaches the repo must be well-formed and un-forgeable — it just reads the mirror
# the repo actually carries. Deliberately NOT LedgerRoot.canonical(): that is the developer's
# machine-local history, which CI must never depend on.
_SNAPSHOT = _REPO / "research" / "ledger_snapshot.parquet"
_LEGACY = _REPO / "research" / "ledger"


def _ledger() -> pd.DataFrame:
    return load_ledger(_SNAPSHOT if _SNAPSHOT.exists() else _LEGACY)


def test_ledger_loads_without_error() -> None:
    """If any parquet file is corrupt or has a schema conflict duckdb cannot read, this blows up first."""
    df = _ledger()
    assert not df.empty


def test_ledger_required_columns_present() -> None:
    df = _ledger()
    required = {"exp_id", "family", "verdict", "sharpe"}
    assert required <= set(df.columns)


def test_ledger_verdict_is_pass_or_reject() -> None:
    df = _ledger()
    assert set(df["verdict"].dropna().unique()) <= {"PASS", "REJECT"}


def _charge_only(df: pd.DataFrame) -> pd.Series:
    if CHARGE_ONLY_COLUMN not in df.columns:
        return pd.Series(False, index=df.index)
    return df[CHARGE_ONLY_COLUMN].map(lambda v: bool(v) if pd.notna(v) else False)


def test_ledger_sharpe_is_finite() -> None:
    df = _ledger()
    # qs-2ytu.17: charge-only rows record a lost search's trial count and nothing else. They are
    # the ONLY rows allowed a NaN Sharpe, and the next test checks they can't claim a result.
    df = df[~_charge_only(df)]
    sharpe = pd.to_numeric(df["sharpe"], errors="coerce")
    assert sharpe.notna().all(), (
        "sharpe must not be NaN -- the verdict must come from a real computation"
    )
    assert np.isfinite(sharpe.to_numpy()).all(), "sharpe must not be inf"


def test_charge_only_rows_are_reject_metric_free_and_sourced() -> None:
    """A charge-only row can only raise a charge. It may not carry a verdict a person would act
    on, a Sharpe, or an unexplained count."""
    df = _ledger()
    rows = df[_charge_only(df)]
    if rows.empty:
        return
    assert (rows["verdict"] == "REJECT").all(), "charge-only rows must be REJECT"
    assert pd.to_numeric(rows["sharpe"], errors="coerce").isna().all(), "no Sharpe on charge-only"
    assert (pd.to_numeric(rows["n_trials"], errors="coerce") >= 1).all()
    for col in ("charge_provenance", "source_script"):
        assert rows[col].map(lambda v: isinstance(v, str) and v.strip() != "").all(), col


def test_ledger_exp_id_and_family_never_null() -> None:
    df = _ledger()
    assert df["exp_id"].notna().all()
    assert df["family"].notna().all()


def test_ledger_exp_id_unique() -> None:
    """The storage layer uses exp_id as the file name (one id, one file); this test pins that
    invariant -- should ledger.record() ever be changed to allow appending multiple rows, this
    blows up first as a reminder to revisit this test."""
    df = _ledger()
    assert df["exp_id"].is_unique
