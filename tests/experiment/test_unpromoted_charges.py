"""Unpromoted charges must be detected (qs-rl86) -- turn "silently missed charges" into a red light.

`family_history` is **deliberately** designed this way: a scratch ledger merges canonical when
read (so a sandbox trial run never **underpays** for existing history), but the reverse -- making
the scratch's own searches visible to future canonical runs -- must go through an explicit
`promote_scratch`, "never implicit".

That decision itself is fine; what is broken is that **forgetting to do it produces no signal**:
pod H's 45 searches lived only in the pod's private ledger this way, and anyone later running the
same family on canonical read prior=0 and **got a normal-looking PASS built on a gate set too
low**. Overcharging is noisy (nothing passes, so you investigate); undercharging is silent.

So what is tested here is not "is charging automatic" but "**can a missed charge be
discovered**".
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.experiment.ledger import LedgerRoot, record, unpromoted_charges


def _write(root: Path, exp_id: str, family: str, n_trials: int) -> None:
    record(
        {
            "exp_id": exp_id,
            "family": family,
            "n_trials": n_trials,
            "sharpe": 0.5,
            "verdict": "REJECT",
        },
        root=LedgerRoot.scratch(root),
    )


def test_a_scratch_row_missing_from_canonical_is_reported(tmp_path: Path) -> None:
    """This is pod H's shape: the search happened, yet canonical knows nothing."""
    canon, pod = tmp_path / "canonical", tmp_path / "pod"
    canon.mkdir()
    _write(pod, "podX_arm1", "some_family", 45)

    found = unpromoted_charges([pod], canonical=LedgerRoot.scratch(canon))

    assert [(c.family, c.exp_id, c.n_trials) for c in found] == [("some_family", "podX_arm1", 45)]


def test_a_row_already_in_canonical_is_not_reported(tmp_path: Path) -> None:
    """Promoted rows must not be reported again -- otherwise this gate stays red, and always-red is
    no gate."""
    canon, pod = tmp_path / "canonical", tmp_path / "pod"
    _write(pod, "podX_arm1", "some_family", 45)
    _write(canon, "podX_arm1", "some_family", 45)

    assert unpromoted_charges([pod], canonical=LedgerRoot.scratch(canon)) == []


def test_the_canonical_ledger_never_reports_itself(tmp_path: Path) -> None:
    """canonical owes nothing to itself; passing it in as a scan source must be a no-op, not report
    every row."""
    canon = tmp_path / "canonical"
    _write(canon, "e2e_thing", "some_family", 3)

    assert unpromoted_charges([canon], canonical=LedgerRoot.scratch(canon)) == []


def test_a_directory_with_no_ledger_is_not_an_error(tmp_path: Path) -> None:
    """A missing or empty scan root is normal (the pod has not run yet), not a failure."""
    canon = tmp_path / "canonical"
    canon.mkdir()

    assert unpromoted_charges([tmp_path / "never_ran"], canonical=LedgerRoot.scratch(canon)) == []


def test_it_reports_every_missing_row_not_just_the_family(tmp_path: Path) -> None:
    """Report at row level, because promote copies idempotently by exp_id -- reporting only the
    family cannot tell you which rows are still missing."""
    canon, pod = tmp_path / "canonical", tmp_path / "pod"
    _write(pod, "arm_a", "fam", 10)
    _write(pod, "arm_b", "fam", 10)
    _write(canon, "arm_a", "fam", 10)

    found = unpromoted_charges([pod], canonical=LedgerRoot.scratch(canon))

    assert [c.exp_id for c in found] == ["arm_b"]


def test_scanning_many_roots_aggregates_them(tmp_path: Path) -> None:
    canon = tmp_path / "canonical"
    canon.mkdir()
    _write(tmp_path / "podA", "a1", "fam_a", 1)
    _write(tmp_path / "podB", "b1", "fam_b", 2)

    found = unpromoted_charges(
        [tmp_path / "podA", tmp_path / "podB"], canonical=LedgerRoot.scratch(canon)
    )

    assert sorted(c.exp_id for c in found) == ["a1", "b1"]


def test_the_charge_it_reports_is_the_one_that_would_be_lost(tmp_path: Path) -> None:
    """n_trials is the reason this gate exists -- the error must say how many searches were missed,
    or nobody knows the cost."""
    canon, pod = tmp_path / "canonical", tmp_path / "pod"
    canon.mkdir()
    _write(pod, "sweep", "big_family", 386)

    (c,) = unpromoted_charges([pod], canonical=LedgerRoot.scratch(canon))

    assert c.n_trials == 386
    assert "386" in str(c)


def test_a_real_run_into_a_scratch_ledger_is_detected(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """e2e: go through the full run_experiment path rather than hand-writing a parquet row.

    A unit test only proves "give me a parquet row and I can compare it". What really needs
    guarding is the pod H situation -- a **real experiment** writes its verdict into a private
    ledger and then nobody promotes. So this test enters through the harness and confirms the
    search really stays in scratch in a detectable form.
    """
    import numpy as np

    from quant.experiment.harness import run_experiment

    canon, sandbox = tmp_path / "canonical", tmp_path / "sandbox"
    canon.mkdir()
    monkeypatch.setenv("QUANT_LEDGER", str(canon))

    idx = pd.date_range("2018-01-01", periods=900, freq="B", tz="UTC")
    rng = np.random.default_rng(11)
    close = pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0004, 0.01, (len(idx), 2)), axis=0),
        index=idx,
        columns=["A", "B"],
    )

    run_experiment(
        lambda b: pd.DataFrame(0.5, index=b["close"].index, columns=b["close"].columns),
        bundle={"close": close},
        family="sandbox_only_family",
        lookback=20,
        holding=5,
        n_trials=7,
        ledger_root=LedgerRoot.scratch(sandbox),
        exp_id="sandbox_run",
        use_ledger_trials=False,
        financing_rate=0.0,
    )

    # the canonical history is unaware of it — which is exactly the silent hole
    from quant.experiment.ledger import family_history

    assert family_history(LedgerRoot.canonical(), "sandbox_only_family") == (0, None)

    # ...and that is now detectable rather than silent
    found = unpromoted_charges([sandbox], canonical=LedgerRoot.canonical())
    assert [(c.family, c.exp_id, c.n_trials) for c in found] == [
        ("sandbox_only_family", "sandbox_run", 7)
    ]


def test_promoting_clears_the_finding(tmp_path: Path) -> None:
    """Detect -> promote -> no longer detected. Without this loop closing, the gate stays red
    forever."""
    from quant.experiment.ledger import promote_scratch

    canon, pod = tmp_path / "canonical", tmp_path / "pod"
    canon.mkdir()
    _write(pod, "arm", "fam", 9)
    assert len(unpromoted_charges([pod], canonical=LedgerRoot.scratch(canon))) == 1

    promote_scratch(pod, dst=LedgerRoot.scratch(canon))

    assert unpromoted_charges([pod], canonical=LedgerRoot.scratch(canon)) == []


# --- the CI gate: silence becomes a red build --------------------------------------------


def test_the_cli_gate_exits_nonzero_and_names_the_cost(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """A gate that only prints and never exits non-zero is no gate -- CI does not go red because of
    stdout."""
    from click.testing import CliRunner

    from quant.cli import cli

    canon, pod = tmp_path / "canonical", tmp_path / "pods" / "podZ" / "ledger"
    canon.mkdir()
    monkeypatch.setenv("QUANT_LEDGER", str(canon))
    _write(pod, "podZ_arm", "podZ_family", 45)

    res = CliRunner().invoke(
        cli, ["check-ledger-charges", "--root", str(pod), "--pods", str(tmp_path / "nopods")]
    )

    assert res.exit_code == 1, res.output
    assert "podZ_family" in res.output
    assert "45" in res.output  # the cost has to be visible, not just the fact


def test_the_cli_gate_is_green_when_everything_is_promoted(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from click.testing import CliRunner

    from quant.cli import cli

    canon, pod = tmp_path / "canonical", tmp_path / "pod"
    monkeypatch.setenv("QUANT_LEDGER", str(canon))
    _write(pod, "arm", "fam", 3)
    _write(canon, "arm", "fam", 3)

    res = CliRunner().invoke(
        cli, ["check-ledger-charges", "--root", str(pod), "--pods", str(tmp_path / "nopods")]
    )

    assert res.exit_code == 0, res.output
