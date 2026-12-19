"""The CLI and the web give different answers to "how many families" on the same `$QUANT_LEDGER`
(qs-e1nu.9).

ADR-0009 moved the verdict ledger out of the repo (`$QUANT_LEDGER`, default `~/.quant/ledger`),
and `readable_ledger()` is the **only read seam** that migration left behind: canonical (use it
if this machine has it) -> git snapshot (cloud CI / doc builds only have the repo) -> the old
in-repo directory from before the migration (so old checkouts can still render).

The web walks through this seam (`_LEDGER_ROOT = readable_ledger()` in
`web/routers/scoreboard.py`), **the CLI does not**: the `--ledger` default in
`experiment/commands.py` is the literal `"research/ledger"`, and that directory has not existed
since the migration. On the same machine and the same ledger, `quant scoreboard` says
"No experiments in research/ledger" while `GET /api/reports/scoreboard` reports the real family
count.

**Why pin the family count and not "the default equals some string"**: the latter pins the
implementation, and a change of spelling gives a false green. The family count is **the fact the
user can see** -- two interfaces must give the same answer to the same question.

Zero network, zero `~/` dependence: the ledger is a parquet freshly built in a tmp directory, and
`$QUANT_LEDGER` points at it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from quant.experiment.commands import scoreboard_cmd
from quant.experiment.ledger import LEDGER_ENV, LedgerRoot, readable_ledger, record

_FAMILIES = ("mom", "rev", "carry")


def _row(exp_id: str, family: str) -> dict[str, Any]:
    return {
        "exp_id": exp_id,
        "family": family,
        "n_trials": 3,
        "n_trials_effective": 3,
        "sharpe": 0.5,
        "verdict": "REJECT",
        "stack": "alpha",
    }


def _seed_canonical_ledger(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> int:
    """One canonical ledger, three families. Returns its family count."""
    monkeypatch.setenv(LEDGER_ENV, str(tmp_path / "canon"))
    for i, fam in enumerate(_FAMILIES):
        record(_row(f"e{i}", fam), root=LedgerRoot.canonical())
    return len(_FAMILIES)


def _cli_family_count(monkeypatch: pytest.MonkeyPatch) -> int:
    """The family count reported by `quant scoreboard` (**without --ledger**)."""
    # CliRunner leaves the cwd where it is; the command's default is a relative path, so running
    # from the repo root is exactly its real usage.
    out = CliRunner().invoke(scoreboard_cmd, [])
    assert out.exit_code == 0, out.output
    if "No experiments in" in out.output:
        return 0
    tail = [ln for ln in out.output.splitlines() if "families ->" in ln]
    assert tail, f"the scoreboard printed no summary line:\n{out.output}"
    return int(tail[-1].split("/")[1].strip().split()[0])


def _web_family_count(monkeypatch: pytest.MonkeyPatch) -> int:
    """The family count reported by `GET /api/reports/scoreboard`.

    The route resolves `_LEDGER_ROOT` at **import time**, so here we re-resolve with the same
    function and patch it in -- equivalent to "start a new process with this environment", without
    actually reloading a FastAPI module.
    """
    from quant.web.routers import scoreboard as web_scoreboard

    monkeypatch.setattr(web_scoreboard, "_LEDGER_ROOT", readable_ledger())
    return int(web_scoreboard.scoreboard_report().counts.families)


def test_the_cli_and_the_web_read_the_same_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Core contract: under the same `$QUANT_LEDGER`, the two interfaces must give the same
    answer for the family count."""
    expected = _seed_canonical_ledger(tmp_path, monkeypatch)

    assert _web_family_count(monkeypatch) == expected
    assert _cli_family_count(monkeypatch) == expected


def test_the_web_side_really_does_see_the_ledger_positive_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Positive control one: the web leg **does** read this ledger.

    Without this, the red above might only mean "both sides read 0" -- in which case it measures
    not a divergence but a fixture that was never set up.
    """
    expected = _seed_canonical_ledger(tmp_path, monkeypatch)

    assert _web_family_count(monkeypatch) == expected == 3


def test_an_explicit_ledger_flag_still_works_positive_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Positive control two: the behaviour of an explicit `--ledger` is unchanged -- the extractor
    can read a family count out of the CLI output.

    This also proves the red above is "the default points to the wrong place", not "this command
    cannot read a number at all".
    """
    _seed_canonical_ledger(tmp_path, monkeypatch)

    out = CliRunner().invoke(scoreboard_cmd, ["--ledger", str(tmp_path / "canon")])

    assert out.exit_code == 0, out.output
    assert "3 families ->" in out.output


def test_readable_ledger_is_the_one_seam_positive_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Positive control three: pin the semantics of the seam -- when canonical exists it must
    answer canonical.

    If `readable_ledger()` itself ever breaks, this goes red first, so the claim above does not
    keep hanging there pretending to hold after the seam no longer does.
    """
    _seed_canonical_ledger(tmp_path, monkeypatch)

    assert Path(LedgerRoot.coerce(readable_ledger()).path) == tmp_path / "canon"
