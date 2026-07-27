"""LedgerRoot (qs-ldg / ADR-0009) — WHICH ledger a run writes to is typed, and moving to a
different root can never buy a cheaper multiple-testing charge.

The hole this closes: ``ledger_root`` was a free ``Path`` at 200+ call sites, so a run could
silently land outside the canonical history — and since the honest cumulative DSR charge is
DERIVED from that history, a fragmented ledger under-charges (the qs-ctdi disaster class
re-entering through storage topology). Real evidence: one batch round put 104 of 197 gated
runs in a fornax scratch dir and lost 33 more to a CI ``git clean``.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.experiment.ledger import (
    LEDGER_ENV,
    LedgerRoot,
    family_history,
    load_ledger,
    promote_scratch,
    record,
)


def _row(exp_id: str, family: str, n_trials: int = 10, sharpe: float = 0.5) -> dict:
    return {
        "exp_id": exp_id,
        "family": family,
        "n_trials": n_trials,
        "n_trials_effective": n_trials,
        "sharpe": sharpe,
        "verdict": "REJECT",
    }


def test_canonical_resolves_env_then_home_default(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv(LEDGER_ENV, str(tmp_path / "shared"))
    lr = LedgerRoot.canonical()
    assert lr.scope == "canonical" and lr.path == tmp_path / "shared"

    monkeypatch.delenv(LEDGER_ENV, raising=False)
    assert LedgerRoot.canonical().path == Path.home() / ".quant" / "ledger"


def test_bare_path_is_treated_as_scratch_not_canonical(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # conservative by design: an unnamed directory must not be trusted as canonical history,
    # because trusting it is the LENIENT direction.
    lr = LedgerRoot.coerce(tmp_path)
    assert lr.scope == "scratch"
    assert LedgerRoot.coerce(LedgerRoot.canonical()).scope == "canonical"


def test_every_row_records_which_ledger_produced_it(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv(LEDGER_ENV, str(tmp_path / "canon"))
    record(_row("a1", "mom"), root=LedgerRoot.canonical())
    record(_row("b1", "mom"), root=LedgerRoot.scratch(tmp_path / "sand"))
    assert load_ledger(LedgerRoot.canonical())["ledger_scope"].tolist() == ["canonical"]
    assert load_ledger(tmp_path / "sand")["ledger_scope"].tolist() == ["scratch"]


def test_scratch_still_pays_the_canonical_prior(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """THE point of the type: switching to a scratch root must not reduce the charge."""
    canon = tmp_path / "canon"
    monkeypatch.setenv(LEDGER_ENV, str(canon))
    # `n_trials_effective` is the RUNNING TOTAL at write time, so successive sweeps of one
    # direction carry a growing charge and _cumulative_trials takes their max (summing would
    # double-count). Three rounds of 10 => the direction owes 30.
    for i, charged in enumerate((10, 20, 30)):
        record(_row(f"canon{i}", "mom", n_trials=charged), root=LedgerRoot.canonical())
    canonical_prior, _ = family_history(LedgerRoot.canonical(), "mom")
    assert canonical_prior == 30

    sandbox = LedgerRoot.scratch(tmp_path / "sand")
    record(_row("s1", "mom", n_trials=10), root=sandbox)
    scratch_prior, _ = family_history(sandbox, "mom")
    # never lenient: the sandbox sees its own row AND the canonical history
    assert scratch_prior >= canonical_prior


def test_scratch_rows_do_not_silently_enter_canonical_history(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # the other direction stays EXPLICIT: a sandbox sweep's charge reaches future canonical
    # runs only via promote_scratch, never implicitly.
    monkeypatch.setenv(LEDGER_ENV, str(tmp_path / "canon"))
    sandbox = LedgerRoot.scratch(tmp_path / "sand")
    record(_row("s1", "mom", n_trials=40), root=sandbox)
    assert family_history(LedgerRoot.canonical(), "mom") == (0, None)

    added = promote_scratch(sandbox)
    assert added == 1
    prior, _ = family_history(LedgerRoot.canonical(), "mom")
    assert prior >= 40
    assert promote_scratch(sandbox) == 0  # idempotent — no double charge


def test_load_ledger_reads_a_single_file_snapshot(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # cloud consumers (web console / docs build) read the derived git mirror, one file.
    src = tmp_path / "dir"
    record(_row("a1", "mom"), root=src)
    record(_row("a2", "rev"), root=src)
    snap = tmp_path / "ledger_snapshot.parquet"
    load_ledger(src).to_parquet(snap, index=False)
    assert sorted(load_ledger(snap)["exp_id"]) == ["a1", "a2"]


def test_load_ledger_empty_root_is_empty_frame(tmp_path) -> None:  # type: ignore[no-untyped-def]
    assert load_ledger(tmp_path / "nothing").empty
    assert isinstance(load_ledger(tmp_path), pd.DataFrame)
