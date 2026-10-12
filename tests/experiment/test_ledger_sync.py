"""Cross-machine ledger sync (qs-kuuy.8 / ADR-0009).

The canonical ledger lives outside the worktree (``$QUANT_LEDGER``) and BOTH this laptop and
fornax hold one, so the two histories drift apart — and because the honest cumulative DSR
charge is DERIVED from that history, a ledger that is only half-synced under-charges exactly
the way a fragmented one does (the qs-ldg failure re-entering through *replication*).

The ticket's premise was "files are immutable and named by ``exp_id``, so a bare
``rsync --ignore-existing`` can never conflict". **These tests exist to check that premise
rather than assume it**, because if it is false, ``--ignore-existing`` does not "avoid
conflicts" — it *silently resolves* them by discarding one side, and a silently discarded
verdict is the worst possible outcome for a multiple-testing charge.

Two production write paths break it, both asserted below against the real code:

* :func:`quant.experiment.ledger.record` stamps ``ledger_scope`` from the ROOT it was handed,
  not from the experiment — so the same run recorded into a canonical root here and a scratch
  root on fornax yields two different files (test 1);
* :func:`quant.experiment.search._record_plateau` REWRITES an already-written ``exp_id`` with
  extra sweep-level columns — so ledger files are write-once-per-run but not immutable, and
  the machine that ran the sweep holds a strictly richer row (test 5).
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.experiment.ledger import LEDGER_ENV, LedgerRoot, load_ledger, record
from quant.experiment.ledger_sync import CONFLICT_DIR, sync_ledgers
from quant.experiment.search import _record_plateau


def _row(exp_id: str, family: str = "mom", sharpe: float = 0.5) -> dict:
    return {
        "exp_id": exp_id,
        "family": family,
        "n_trials": 10,
        "n_trials_effective": 10,
        "sharpe": sharpe,
        "verdict": "REJECT",
    }


def test_same_run_two_roots_diverges_on_ledger_scope(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """PREMISE CHECK — "same exp_id ⇒ same bytes" is FALSE for the real write path.

    ``record`` stamps which ROOT produced the row, and a fornax batch writing to a scratch
    root records the identical experiment as ``scratch`` while this laptop records it as
    ``canonical``. A bare ``rsync --ignore-existing`` would therefore silently keep whichever
    side it reached first."""
    here, there = tmp_path / "here", tmp_path / "there"
    monkeypatch.setenv(LEDGER_ENV, str(here))
    record(_row("e1"), root=LedgerRoot.canonical())
    record(_row("e1"), root=LedgerRoot.scratch(there))

    # the divergence is real, and it is in the DATA, not just on disk
    assert load_ledger(here).iloc[0]["ledger_scope"] == "canonical"
    assert load_ledger(there).iloc[0]["ledger_scope"] == "scratch"
    assert (here / "e1.parquet").read_bytes() != (there / "e1.parquet").read_bytes()

    # ...but the EXPERIMENT is the same, so this must not be reported as a content conflict
    # (it would make every synced row a false alarm) and must not overwrite either side.
    report = sync_ledgers(here, there)
    assert report.conflicts == ()
    assert [d.exp_id for d in report.provenance_divergences] == ["e1"]
    assert load_ledger(here).iloc[0]["ledger_scope"] == "canonical"
    assert load_ledger(there).iloc[0]["ledger_scope"] == "scratch"


def test_disjoint_rows_merge_in_both_directions(tmp_path) -> None:  # type: ignore[no-untyped-def]
    here, there = tmp_path / "here", tmp_path / "there"
    record(_row("only_here"), root=here)
    record(_row("only_there"), root=there)

    report = sync_ledgers(here, there)

    assert sorted(load_ledger(here)["exp_id"]) == ["only_here", "only_there"]
    assert sorted(load_ledger(there)["exp_id"]) == ["only_here", "only_there"]
    assert report.copied_to_left == ("only_there",)
    assert report.copied_to_right == ("only_here",)
    assert report.ok


def test_identical_content_copies_nothing(tmp_path) -> None:  # type: ignore[no-untyped-def]
    here, there = tmp_path / "here", tmp_path / "there"
    record(_row("e1"), root=here)
    record(_row("e1"), root=there)  # both scratch → same scope, same cells

    report = sync_ledgers(here, there)

    assert report.identical == ("e1",)
    assert report.copied_to_left == () and report.copied_to_right == ()
    assert report.conflicts == () and report.provenance_divergences == ()


def test_content_conflict_keeps_both_versions_and_reports(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """The escape hatch the premise failure forces: never silently pick a winner."""
    here, there = tmp_path / "here", tmp_path / "there"
    record(_row("e1", sharpe=0.5), root=here)
    record(_row("e1", sharpe=1.7), root=there)

    report = sync_ledgers(here, there)

    assert not report.ok
    assert [c.exp_id for c in report.conflicts] == ["e1"]
    # neither live row was overwritten
    assert float(load_ledger(here).iloc[0]["sharpe"]) == 0.5
    assert float(load_ledger(there).iloc[0]["sharpe"]) == 1.7
    # ...and each side now holds the peer's version too, so nothing is lost
    assert float(pd.read_parquet(here / CONFLICT_DIR / "e1.peer.parquet").iloc[0]["sharpe"]) == 1.7
    assert float(pd.read_parquet(there / CONFLICT_DIR / "e1.peer.parquet").iloc[0]["sharpe"]) == 0.5


def test_plateau_backfill_makes_the_same_exp_id_diverge(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """PREMISE CHECK 2 — ledger files are not immutable: a sweep rewrites its own rows.

    ``search._record_plateau`` is production code that re-``record``s an existing ``exp_id``
    with sweep-level columns appended. The machine that ran the sweep therefore holds a
    strictly richer row for an exp_id the other machine already has."""
    here, there = tmp_path / "here", tmp_path / "there"
    record(_row("e1"), root=here)
    record(_row("e1"), root=there)
    _record_plateau(
        pd.DataFrame([{"exp_id": "e1", "plateau_ratio": 0.8, "gate_plateau": "ok"}]),
        ledger_root=here,
    )

    report = sync_ledgers(here, there)

    assert [c.exp_id for c in report.conflicts] == ["e1"]
    assert not report.ok


def test_missing_column_equals_null_column(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Schema evolution is not a conflict: ``load_ledger`` reads an absent column as NULL
    (``union_by_name``), so a row that merely lacks a later column says the same thing."""
    here, there = tmp_path / "here", tmp_path / "there"
    record(_row("e1"), root=here)
    record({**_row("e1"), "ts_beta": float("nan")}, root=there)

    report = sync_ledgers(here, there)

    assert report.identical == ("e1",) and report.ok


def test_conflict_quarantine_is_invisible_to_load_ledger(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Quarantined peers must not become extra ledger rows — a duplicated exp_id would
    inflate ``n_runs`` and the cumulative charge. ``load_ledger`` globs non-recursively, so
    the subdirectory is out of reach; this pins that."""
    here, there = tmp_path / "here", tmp_path / "there"
    record(_row("e1", sharpe=0.5), root=here)
    record(_row("e1", sharpe=1.7), root=there)
    sync_ledgers(here, there)

    assert len(load_ledger(here)) == 1
    assert (here / CONFLICT_DIR / "e1.peer.parquet").exists()


def test_sync_is_idempotent(tmp_path) -> None:  # type: ignore[no-untyped-def]
    here, there = tmp_path / "here", tmp_path / "there"
    record(_row("only_here"), root=here)
    record(_row("only_there"), root=there)
    sync_ledgers(here, there)

    second = sync_ledgers(here, there)

    assert second.copied_to_left == () and second.copied_to_right == ()
    assert sorted(second.identical) == ["only_here", "only_there"]


def test_dry_run_writes_nothing(tmp_path) -> None:  # type: ignore[no-untyped-def]
    here, there = tmp_path / "here", tmp_path / "there"
    record(_row("only_here"), root=here)
    record(_row("e1", sharpe=0.5), root=here)
    record(_row("e1", sharpe=1.7), root=there)

    report = sync_ledgers(here, there, dry_run=True)

    assert report.copied_to_right == ("only_here",)
    assert [c.exp_id for c in report.conflicts] == ["e1"]
    assert sorted(p.name for p in Path(there).glob("*.parquet")) == ["e1.parquet"]
    assert not (here / CONFLICT_DIR).exists()


def test_list_valued_cells_fingerprint_instead_of_crashing(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """``factor_ids`` is list-valued; ``pd.isna`` on an array is an array, so the null filter
    raised ``ValueError`` the first time such a row existed on BOTH sides (2026-10-12: 12
    ``macroflow_*`` rows broke every sync after their first replication). An empty list is
    as null as a missing column; a non-empty one is content and must reach the hash."""
    from quant.experiment.ledger_sync import row_fingerprint, sync_ledgers

    left, right = tmp_path / "left", tmp_path / "right"
    left.mkdir()
    right.mkdir()
    base = {"exp_id": "macroflow_x", "family": "macroflow", "sharpe": 0.1}
    pd.DataFrame([{**base, "factor_ids": []}]).to_parquet(left / "macroflow_x.parquet")
    pd.DataFrame([base]).to_parquet(right / "macroflow_x.parquet")
    report = sync_ledgers(left, right)
    assert report.ok, report.summary()

    pd.DataFrame([{**base, "factor_ids": ["f1", "f2"]}]).to_parquet(right / "macroflow_x.parquet")
    assert row_fingerprint(left / "macroflow_x.parquet") != row_fingerprint(
        right / "macroflow_x.parquet"
    )
