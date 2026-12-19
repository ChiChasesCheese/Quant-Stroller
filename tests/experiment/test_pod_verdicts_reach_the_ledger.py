"""A pod that has produced a verdict must be traceable into the ledger (qs-pfpf).

`quant check-ledger-charges` (qs-rl86) catches "the scratch **directory** has rows canonical has
never seen". It cannot catch the more complete failure: **no ledger was ever written**.
`margin_flow` / `billboard_flow` / `earnings_preannouncement` are exactly this class -- they have
a pod, a results JSON and `verdict_gates`, and not one row in the ledger.

The inventory exposed the root cause, which is more structural than "someone forgot": **the old
pods' results JSON has no `family` field at all** (only `label` / `verdict_gates` /
`headline_sharpe_5fold_oos`), and the pods' ledger directories are gitignored (the real ones
live on fornax). **Nothing binds a pod's output to a family**, so missed charges could not be
discovered -- which is exactly why this stayed silent.

So the criterion has two parts, both depending only on **committed** files, so it also holds in
cloud CI:

1. A pod that produced a verdict **must declare a family** -- otherwise the search can never be
   attributed;
2. A pod that declared a family but has zero rows in the ledger -- the search happened and was
   never charged.

The existing stock is handled with an "allowlist that can only shrink" (the repo's
`test_layer_discipline` already uses the same pattern): the debt is visible and cannot grow,
while the gate can be green today. **A gate that is always red is no gate.**
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from quant.experiment.ledger import pod_verdicts_without_ledger


def _pod(root: Path, name: str, payload: dict[str, object]) -> Path:
    d = root / name
    d.mkdir(parents=True)
    (d / "results.json").write_text(json.dumps(payload))
    return d


def _ledger(families: list[str]) -> pd.DataFrame:
    return pd.DataFrame([{"exp_id": f"e{i}", "family": f} for i, f in enumerate(families)])


def test_a_pod_that_declared_a_verdict_but_no_family_is_unattributable(tmp_path: Path) -> None:
    """Without a family, the search can never be attributed to any direction -- the root cause of
    silent missed charges, not a minor flaw."""
    _pod(tmp_path, "podX", {"label": "x", "verdict_gates": {"deflated_sharpe": "fail"}})

    (f,) = pod_verdicts_without_ledger(tmp_path, _ledger(["other"]))

    assert f.pod == "podX"
    assert f.family is None
    assert "family" in f.reason


def test_a_declared_family_with_zero_ledger_rows_is_reported(tmp_path: Path) -> None:
    """The search happened (there is a verdict), yet not one row reached the ledger."""
    _pod(tmp_path, "podY", {"family": "never_gated", "verdict": "REJECT"})

    (f,) = pod_verdicts_without_ledger(tmp_path, _ledger(["something_else"]))

    assert (f.pod, f.family) == ("podY", "never_gated")
    assert "ledger" in f.reason


def test_a_pod_whose_family_is_in_the_ledger_is_clean(tmp_path: Path) -> None:
    """This gate must be able to turn green."""
    _pod(tmp_path, "podZ", {"family": "charged", "verdict": "REJECT"})

    assert pod_verdicts_without_ledger(tmp_path, _ledger(["charged"])) == []


def test_a_pod_with_no_verdict_yet_is_not_a_finding(tmp_path: Path) -> None:
    """A pod directory that has not produced a verdict yet (only README / spec) owes no charge --
    alerting on it would keep this gate lit for all work in progress."""
    d = tmp_path / "podPlanned"
    d.mkdir()
    (d / "README.md").write_text("spec only, nothing has run")

    assert pod_verdicts_without_ledger(tmp_path, _ledger([])) == []


def test_the_legacy_allowlist_suppresses_known_debt(tmp_path: Path) -> None:
    """Existing debt is visible but does not block; new debt must go red immediately."""
    _pod(tmp_path, "podOld", {"label": "x", "verdict_gates": {}})
    _pod(tmp_path, "podNew", {"label": "y", "verdict_gates": {}})

    found = pod_verdicts_without_ledger(tmp_path, _ledger([]), allow={"podOld"})

    assert [f.pod for f in found] == ["podNew"]


def test_an_allowlisted_pod_that_got_fixed_is_reported_as_stale(tmp_path: Path) -> None:
    """The allowlist can only shrink. An entry that has been fixed but left on the list is the
    hiding place for the next omission -- same discipline as
    `test_legacy_allowlist_only_shrinks`."""
    _pod(tmp_path, "podFixed", {"family": "charged", "verdict": "REJECT"})

    found = pod_verdicts_without_ledger(tmp_path, _ledger(["charged"]), allow={"podFixed"})

    assert [f.pod for f in found] == ["podFixed"]
    assert "allowlist" in found[0].reason


def test_the_family_can_be_nested_anywhere_in_the_json(tmp_path: Path) -> None:
    """Different pods have different JSON structures; attribution must not fail because of nesting
    depth."""
    _pod(tmp_path, "podNested", {"meta": {"run": {"family": "deep_fam"}}, "verdict": "REJECT"})

    (f,) = pod_verdicts_without_ledger(tmp_path, _ledger(["other"]))

    assert f.family == "deep_fam"


def test_the_shipped_allowlist_is_accurate_and_only_shrinks() -> None:
    """Every allowlist entry must **still owe a charge right now**. An entry that has been fixed
    but left on the list is the hiding place for the next omission -- the same discipline as
    `test_legacy_allowlist_only_shrinks`, and why this gate does not decay into decoration."""
    from quant.experiment.ledger import (
        LEGACY_UNCHARGED_PODS,
        load_ledger,
        readable_ledger,
    )

    pods = Path("research/pods")
    if not pods.is_dir():  # a checkout without the research zone
        return
    stale = [
        f.pod
        for f in pod_verdicts_without_ledger(
            pods, load_ledger(readable_ledger()), allow=LEGACY_UNCHARGED_PODS
        )
        if "allowlist" in f.reason
    ]
    assert not stale, (
        f"these pods are charged now — remove them from LEGACY_UNCHARGED_PODS: {stale}"
    )


def test_no_pod_outside_the_allowlist_is_uncharged() -> None:
    """A newly added pod must go red immediately. This guards "debt is visible but cannot grow"."""
    from quant.experiment.ledger import (
        LEGACY_UNCHARGED_PODS,
        load_ledger,
        readable_ledger,
    )

    pods = Path("research/pods")
    if not pods.is_dir():
        return
    new = [
        str(f)
        for f in pod_verdicts_without_ledger(
            pods, load_ledger(readable_ledger()), allow=LEGACY_UNCHARGED_PODS
        )
        if "allowlist" not in f.reason
    ]
    assert not new, "a pod reached a verdict the ledger cannot account for:\n  " + "\n  ".join(new)


# ---------------------------------------------------------------------------------------------
# qs-6yyk.25: same question, a second, independent instrument.
#
# Everything above reads pod RESULTS JSON (whichever `family`/`verdict_gates` key it happens to
# nest under) against whichever ledger `readable_ledger()` resolves to — canonical
# (`~/.quant/ledger`) when present, since that is what a developer machine actually has. That
# instrument is unusable from a fresh CI checkout: canonical lives outside every worktree, so a
# cloud runner sees only the mirror it just cloned.
#
# This second instrument reads pod eval.py SOURCE CODE (every `family=` literal it writes,
# resolved through simple ``FAMILY = "..."``-style indirection — see
# `scripts/backfill_ledger_source_script.literals_in_script`) against the COMMITTED MIRROR
# (`research/ledger_snapshot.parquet`) specifically, so it is honest in CI too. It is narrower in
# one way (module-level string constants only — a family built from an f-string or a loop is
# invisible here, same trade-off `scripts/backfill_ledger_source_script.py` makes) and broader in
# another (every family literal a script writes, not just the first one `_find_family` happens to
# find in a JSON blob).
#
# The two instruments can disagree, and here they do: podG_shareholder_count's `shareholder_count`
# family is measured PRESENT in this mirror (and in canonical) by this instrument, while the
# JSON-based `pod_verdicts_without_ledger` above still carries it on `LEGACY_UNCHARGED_PODS` as
# uncharged. That discrepancy is left exactly as measured — reconciling it is `qs-pfpf`'s
# allowlist, not this ticket's job (qs-6yyk.25 is instructed to report facts, not invent
# verdicts). podB/C/G/H/O below are asserted PRESENT precisely so a future change that breaks
# either instrument's plumbing shows up as a *different* kind of failure than an xfail flipping
# XPASS.
def _literals_in_script(path: Path) -> frozenset[str]:
    from scripts.backfill_ledger_source_script import literals_in_script

    families, _exp_ids = literals_in_script(path)
    return frozenset(families)


def _mirror_family_index() -> pd.DataFrame:
    from quant.experiment.ledger import MIRROR_SNAPSHOT

    return pd.read_parquet(MIRROR_SNAPSHOT)


#: (pod, family literal) pairs measured absent from `research/ledger_snapshot.parquet` at the
#: time this test was written (2026-08-18). Confirmed absent from the developer-machine canonical
#: ledger too, EXCEPT `cn_ew_bench` (present in canonical, just not yet re-synced into this git
#: snapshot — `scripts/refresh_ledger_mirror.py` closes that one; it is listed here anyway
#: because the AC for this instrument is "in the committed mirror", not "anywhere on some
#: machine"). podA/D/E are the pods qs-6yyk.25 was filed to confirm; F/F2/I/J/K/L are what "and
#: any others you find" turned up along the way — mostly the `cn_ew_bench` benchmark family
#: several pods share, and one continuation family (`earnings_preannounce_neutral`, written by
#: both podF2 and podL, a deliberate same-family weak-lead continuation per their own module
#: docstrings) that never independently reached the mirror either.
_MISSING_FROM_MIRROR: frozenset[tuple[str, str]] = frozenset(
    # qs-2ytu.17 (podAE, #752, 2026-10-13): the PM promoted 16 charge-only back-fill rows
    # (podA/D/E/F/F2/J/K/L + ipo_first_month) into canonical and the mirror; every former
    # entry here XPASSed and was removed. qs-2ytu.1 earlier cleared the cn_ew_bench /
    # cn_lockup_supply entries. The set may only stay empty or shrink.
)


def _collect_pod_eval_family_params() -> list[object]:
    pods_dir = Path("research/pods")
    if not pods_dir.is_dir():
        return []
    params: list[object] = []
    for d in sorted(pods_dir.iterdir()):
        eval_py = d / "eval.py"
        if not eval_py.is_file():
            continue
        for family in sorted(_literals_in_script(eval_py)):
            marks: tuple[object, ...] = ()
            if (d.name, family) in _MISSING_FROM_MIRROR:
                marks = (
                    pytest.mark.xfail(
                        strict=True,
                        reason=(
                            f"qs-6yyk.25: {d.name} writes family={family!r} but it never "
                            "reached the committed mirror ledger (research/ledger_snapshot"
                            ".parquet) — the search happened, the charge is unaccounted for"
                        ),
                    ),
                )
            params.append(pytest.param(d.name, family, marks=marks, id=f"{d.name}-{family}"))
    return params


@pytest.mark.parametrize("pod, family", _collect_pod_eval_family_params())
def test_every_pod_eval_family_literal_reaches_the_mirror_ledger(pod: str, family: str) -> None:
    """Every ``family=`` literal a pod's ``eval.py`` actually writes must show up in the
    committed mirror ledger — independent of, and a stricter reading than,
    ``pod_verdicts_without_ledger`` above (see the module comment just before this block for how
    the two instruments differ and where they currently disagree)."""
    mirror_families = set(_mirror_family_index()["family"].astype(str))
    assert family in mirror_families, (
        f"{pod}'s eval.py writes family={family!r} via run_experiment, but no ledger row in "
        "research/ledger_snapshot.parquet carries that family — the search happened and the "
        "multiple-testing charge is unaccounted for"
    )
