"""LedgerRoot (qs-ldg / ADR-0009) — WHICH ledger a run writes to is typed, and moving to a
different root can never buy a cheaper multiple-testing charge.

The hole this closes: ``ledger_root`` was a free ``Path`` at 200+ call sites, so a run could
silently land outside the canonical history — and since the honest cumulative DSR charge is
DERIVED from that history, a fragmented ledger under-charges (the qs-ctdi disaster class
re-entering through storage topology). Real evidence: one batch round put 104 of 197 gated
runs in a fornax scratch dir and lost 33 more to a CI ``git clean``.
"""

from __future__ import annotations

import warnings
from pathlib import Path

import duckdb
import pandas as pd
import pytest

from quant.experiment.ledger import (
    LEDGER_ENV,
    LedgerReadDegraded,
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


# ADR-0004 bought lock-free parallel writes; the cost is paid on the read side: a directory being
# appended to by three processes is a moving target. In production the shape is duckdb's
# TProtocolException while listing a churning directory (a later serial re-read is clean, no file
# corruption); here it is constructed by "mixing in one unreadable file", which takes the same
# fault-tolerance path.
#
# Tolerance is **open to the display surface only** (qs-e1nu.23): reading one row fewer = charging
# one trial fee fewer, and the billing path writes that shrunken N permanently into the
# append-only log. The four tests below pin both directions.


def test_one_unreadable_file_does_not_blind_a_display_reader(tmp_path) -> None:  # type: ignore[no-untyped-def]
    root = tmp_path / "led"
    record(_row("a1", "fam"), root=root)
    record(_row("a2", "fam"), root=root)
    good = (root / "a1.parquet").read_bytes()
    (root / "torn.parquet").write_bytes(good[: len(good) // 2])
    with pytest.warns(LedgerReadDegraded):
        df = load_ledger(root, tolerate_unreadable=True)
    assert sorted(df["exp_id"]) == ["a1", "a2"]


def test_a_dropped_row_is_never_dropped_quietly(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Reading one row fewer = charging one trial fee fewer. Skipping is fine, silence is not --
    undercharging is the one direction that must never happen quietly."""
    root = tmp_path / "led"
    record(_row("a1", "fam"), root=root)
    (root / "torn.parquet").write_bytes(b"not a parquet")
    with pytest.warns(LedgerReadDegraded, match="UNDER-charge") as caught:
        load_ledger(root, tolerate_unreadable=True)
    assert "torn.parquet" in str(caught[0].message)


def test_a_clean_directory_reads_without_any_warning(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Tolerance must not become "quietly reading less": on a clean directory it neither drops rows
    nor makes noise."""
    root = tmp_path / "led"
    for i in range(4):
        record(_row(f"a{i}", "fam"), root=root)
    with warnings.catch_warnings():
        warnings.simplefilter("error", LedgerReadDegraded)
        assert sorted(load_ledger(root)["exp_id"]) == ["a0", "a1", "a2", "a3"]
        assert sorted(load_ledger(root, tolerate_unreadable=True)["exp_id"]) == [
            "a0",
            "a1",
            "a2",
            "a3",
        ]


def test_tolerance_is_opt_in_and_the_default_read_raises(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Strict by default = main's behaviour. Tolerance is declared by the call site itself, not
    quietly granted by this seam.

    Display surfaces (scoreboard / web / docs) degrade as usual once they explicitly opt in; any
    read that does not declare it -- including ``scripts/refresh_ledger_mirror.py``, which
    **writes** what it reads into the mirror the cloud reads -- still raises.
    """
    root = tmp_path / "led"
    record(_row("a1", "fam"), root=root)
    (root / "torn.parquet").write_bytes(b"not a parquet")

    with pytest.raises(duckdb.Error):
        load_ledger(root)

    with pytest.warns(LedgerReadDegraded):
        assert sorted(load_ledger(root, tolerate_unreadable=True)["exp_id"]) == ["a1"]


def test_the_billing_path_refuses_to_charge_from_a_broken_ledger(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """**The core of F5**: ``family_history`` hitting a persistently unreadable file must raise,
    not undercharge.

    A degraded read turns a loud crash into "silently undercounting N", and that shrunken N is
    permanently written into the append-only log via ``finish_experiment`` -- a display-layer
    fault can be refreshed, an underpayment written into the log cannot.

    Measured before the fix with **this fixture**: ``family_history`` healthy returns
    ``(40, 0.129)``; with ``a3`` broken -> ``(30, 0.100)``, **no raise**, only a
    ``LedgerReadDegraded`` warning -- the multiple-testing N is undercharged by 25%. After the
    fix the same step raises ``duckdb.Error``.
    """
    monkeypatch.setenv(LEDGER_ENV, str(tmp_path / "empty_canonical"))  # stay sealed
    root = tmp_path / "led"
    for i in range(4):
        record(_row(f"a{i}", "fam", n_trials=10 * (i + 1), sharpe=0.1 * i), root=root)
    prior, _ = family_history(root, "fam")
    assert prior == 40  # max n_trials_effective of that lineage

    good = (root / "a0.parquet").read_bytes()
    (root / "a3.parquet").write_bytes(good[: len(good) // 2])  # persistent corruption, not a race

    with pytest.raises(duckdb.Error):
        family_history(root, "fam")

    # And this is exactly what happened before the fix: same ledger, N undercharged by 25%, only one
    # warning.
    with pytest.warns(LedgerReadDegraded):
        assert int(load_ledger(root, tolerate_unreadable=True)["n_trials_effective"].max()) == 30


def test_the_degraded_read_returns_the_same_dtypes_as_the_healthy_one(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Both read paths must produce the same table. Reading file by file and then ``pd.concat``
    upcasts Int64 to float64, which makes "tolerance" a behaviour fork nobody tested; the degraded
    read therefore became "probe out the bad file -> survivors read in one pass"."""
    root = tmp_path / "led"
    for i in range(3):
        record(_row(f"a{i}", "fam"), root=root)
    healthy = load_ledger(root)

    (root / "torn.parquet").write_bytes(b"not a parquet")
    with pytest.warns(LedgerReadDegraded):
        degraded = load_ledger(root, tolerate_unreadable=True)

    assert degraded.dtypes.astype(str).to_dict() == healthy.dtypes.astype(str).to_dict()
    pd.testing.assert_frame_equal(
        degraded.sort_values("exp_id").reset_index(drop=True),
        healthy.sort_values("exp_id").reset_index(drop=True),
    )
