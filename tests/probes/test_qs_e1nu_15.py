"""The CI dead-key canary does not sound: `baseline.yml` does not hand `QUANT_BASELINE_STRICT` to
that job (qs-e1nu.15).

## Defect

The **entire point** of the `baseline-remote` job is to monitor "remote source and supply
pipeline health" -- it is the repo's only dead-key detector (a cron canary every Tuesday 07:23
UTC). And qs-wm55 (#637) changed EODHD's 401/403 from ERROR to a skip with a reason: a correct
diagnosis for a dev machine (being unable to supply the cache is the same situation as "no
key"), but for this job it **switches the alarm off** -- when a key exists but is dead, the
job goes from red to green-with-skips, reporting all-clear at exactly the moment it should
scream.

#637 already took the read end into `tests/conftest.py`: once `QUANT_BASELINE_STRICT` is
non-empty, an auth failure still `raise`s instead of `pytest.skip` (see the branch in
`pytest_runtest_setup` of that file). **But the other half of the switch is in the workflow**
-- without that env line, the strict branch is never reached on CI, and however correct the
read end is it is just dead code. This ticket adds that line (the step of `baseline-remote`
that runs pytest), and this file is its executable criterion.

Behaviour before/after: **locally** a dead key still skips (dev machines do not set this
switch; #637's courtesy is unchanged); on **CI** a dead key goes from green-with-skips back to
red. For forks/PRs without the secret configured both sides are unchanged -- that step does not
run at all.

## Why "the workflow has this env line" = "the canary sounds on CI"

Every link in this chain of reasoning already has someone guarding it; this probe only adds the last
link (the env is in place):

| link | who guards it |
|---|---|
| strict non-empty => conftest re-raises on auth failure instead of skipping | `tests/probes/test_qs_wm55.py::test_the_ci_canary_opts_out_of_the_courtesy` |
| the same switch also holds on the provision fallback of the replay golden | `tests/probes/test_qs_e1nu_19.py::test_the_ci_canary_opts_out_of_the_courtesy_positive_control` |
| **the env really appears in the step of that job that runs pytest** | <- this file |
| the switch name is spelled the same at both ends | <- this file (the workflow's key == the key conftest reads) |
| collecting 0 => loud failure (pytest exit 5) is not broken | <- this file |
| no secret => both sides stay a green no-op | <- this file |

The two downstream links are **not duplicated here**: re-implementing the 401 wiring would just give
one contract two copies that drift independently.

## Boundary

This file only reads the text/structure of `.github/workflows/baseline.yml`, with zero network,
zero vendor, and no env changes -- it asks "what environment will that CI machine be handed",
not "what does conftest do once it has the environment" (that is the first two rows of the
table above).
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path
from typing import Any

import pytest
import yaml

#: The switch name -- both ends must be the same string; the misspelled half fails silently (see the
#: same-name consistency test).
_SWITCH = "QUANT_BASELINE_STRICT"
#: The gated job: the only one in the workflow that really goes and asks a vendor.
_JOB = "baseline-remote"
#: Repo root -- two levels up from tests/probes/<file>.
_ROOT = Path(__file__).resolve().parents[2]
_WORKFLOW = _ROOT / ".github" / "workflows" / "baseline.yml"
#: conftest reads the **truthiness** of `os.environ.get(...)`, so `"0"` / `"false"` would turn
#: strict **on**, while whoever wrote them clearly thought they turned it off. Forbid these
#: values that look like "off", so the file cannot lie.
_FALSY_LOOKING = frozenset({"", "0", "false", "no", "off", "none", "null"})


def _workflow_doc(path: Path = _WORKFLOW) -> dict[str, Any]:
    """Parse the workflow.

    Note that PyYAML is YAML 1.1: `on:` is parsed as the boolean key `True`, not the string
    `"on"` -- this file does not assert on triggers, but the next person who wants to will step
    on this.
    """
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(doc, dict), f"{path} is not a mapping"
    return doc


def _job(doc: dict[str, Any], name: str = _JOB) -> dict[str, Any]:
    jobs = doc.get("jobs") or {}
    assert name in jobs, f"the workflow has no job `{name}` (existing: {sorted(jobs)})"
    job = jobs[name]
    assert isinstance(job, dict)
    return job


def _pytest_step(job: dict[str, Any]) -> dict[str, Any]:
    """The step of the job that really invokes pytest -- env attached anywhere else does not count."""
    steps = [s for s in (job.get("steps") or []) if isinstance(s, dict)]
    running = [s for s in steps if "pytest" in str(s.get("run") or "")]
    assert len(running) == 1, f"expected exactly one step running pytest, got {len(running)}"
    return running[0]


def _effective_env(
    doc: dict[str, Any], job: dict[str, Any], step: dict[str, Any]
) -> dict[str, str]:
    """The environment GitHub Actions hands to this step's process: workflow < job < step, the
    latter overriding the former.

    All three layers must be collected: putting the env on the job and on the step are
    **equivalent** for the behaviour under test, and a detector that recognises only one layer
    would raise a false red on a perfectly correct change (and a false red eventually gets
    switched off).
    """
    env: dict[str, str] = {}
    for scope in (doc, job, step):
        for key, value in (scope.get("env") or {}).items():
            env[str(key)] = str(value)
    return env


def _gate_string_literals(path: Path) -> set[str]:
    """All string literals that appear **inside the body** of `pytest_runtest_setup` in
    `tests/conftest.py`.

    Uses the AST rather than regex/substring: a whole-file grep would count a switch name
    mentioned in a docstring or comment as "reading it", whereas this probe asks precisely
    whether **the gate function itself** reads it -- a switch written in a comment takes no
    effect.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "pytest_runtest_setup":
            return {
                n.value
                for n in ast.walk(node)
                if isinstance(n, ast.Constant) and isinstance(n.value, str)
            }
    raise AssertionError("pytest_runtest_setup not found in tests/conftest.py")


def test_the_ci_canary_runs_under_the_strict_switch() -> None:
    """Claim: the step that runs the baseline e2e must carry the strict switch, and its value must
    not be a string that "looks like off".

    Without it, after #637 a present-but-dead key on CI takes the skip branch -- the job is
    green, the cron reports all-clear on schedule every week, while the one thing it exists to
    report (vendor/pipeline health) is breaking.

    It turned green in this ticket's fix, and `xfail(strict=True)` was removed with it (the red
    version is in the commit history); from then on it is a permanent regression guard --
    whoever deletes that env line sees it go red immediately.
    """
    doc = _workflow_doc()
    job = _job(doc)
    env = _effective_env(doc, job, _pytest_step(job))

    assert _SWITCH in env, (
        f"the step of {_JOB} that runs pytest has no {_SWITCH}; existing env: {sorted(env)}"
    )
    assert env[_SWITCH].strip().lower() not in _FALSY_LOOKING, (
        f"{_SWITCH}={env[_SWITCH]!r}: conftest reads the truthiness, this value would turn strict **on**, "
        'but whoever reads it will think it is off -- use "1"'
    )


def test_the_switch_name_matches_the_one_the_gate_reads() -> None:
    """Same name at both ends: the key the workflow writes must **be** the one the conftest gate
    function reads.

    This is the quietest failure point in the whole chain -- `QUANT_BASELINE_STRICT` spelled as
    `QUANT_BASELINE_STRICT_MODE`: the workflow is still valid, conftest is still valid, the job
    is still green, and the canary still does not sound. No test on either side can see it
    alone.
    """
    assert _SWITCH in _gate_string_literals(_ROOT / "tests" / "conftest.py"), (
        f"pytest_runtest_setup in tests/conftest.py does not read {_SWITCH}"
    )


def test_zero_collected_still_fails_loudly() -> None:
    """One of the existing semantics this ticket must not break: when the marker collects 0, the job
    must be red.

    The mechanism is at **collection time**: when `-m baseline_data` matches no case pytest
    exits 5 and the job fails with it -- this is the defence against "someone moves the
    baseline tests out of test_cli.py" (confirmed in the #637 re-review). The strict switch
    changes the post-collection setup behaviour, and the two are unrelated; but any form that
    swallows the exit code (`|| true`, `continue-on-error`) would switch off both gates at
    once, so they are pinned together.
    """
    doc = _workflow_doc()
    job = _job(doc)
    step = _pytest_step(job)
    run = str(step["run"])

    assert "-m baseline_data" in run, (
        "without the marker filter, the job is no longer a baseline-only gate"
    )
    assert "tests/cli/test_cli.py" in run, (
        "the collect scope must be pinned to that file: the lean job installs only dev/backtest/nautilus, and collecting the whole tree gives ImportError"
    )
    assert "||" not in run, f"`||` swallows pytest's exit code (including exit 5): {run!r}"
    assert step.get("continue-on-error") is not True
    assert job.get("continue-on-error") is not True


def test_a_missing_secret_still_no_ops_green() -> None:
    """Existing semantics 2: forks/PRs without a secret both still skip (green no-op).

    The strict switch only matters once the step **runs**. Without a key that step does not
    execute at all (the `have` guard of `steps.key`), so this ticket does not turn "no secret
    configured" red -- the ticket's AC "no key: both sides skip" holds precisely thanks to this
    guard.
    """
    doc = _workflow_doc()
    job = _job(doc)
    steps = [s for s in (job.get("steps") or []) if isinstance(s, dict)]

    key_step = [s for s in steps if s.get("id") == "key"]
    assert key_step, "the step that probes for the secret is missing"
    assert "EODHD_API_KEY" in (key_step[0].get("env") or {})
    assert str(_pytest_step(job).get("if") or "") == "steps.key.outputs.have == 'true'"


def test_the_detector_rings_on_a_workflow_without_the_switch_positive_control() -> None:
    """Positive control: give it a workflow with a **known defect** (the shape before this ticket's
    fix); does it fire?

    Without this, the claim above could turn green merely because `_effective_env` always
    returns a dict containing the switch -- then the probe never had the ability to answer
    wrong (the lesson of qs-ge8a).
    """
    doc = _workflow_doc()
    job = _job(doc)
    stripped = {k: v for k, v in (_pytest_step(job).get("env") or {}).items() if k != _SWITCH}
    without = {"env": doc.get("env"), "jobs": {_JOB: dict(job, env=None)}}
    step_env = _effective_env(without, without["jobs"][_JOB], {"env": stripped})

    assert _SWITCH not in step_env


@pytest.mark.parametrize("scope", ["workflow", "job", "step"])
def test_the_detector_sees_the_switch_at_every_scope_positive_control(scope: str) -> None:
    """Positive control: all three layers of env count -- the detector does not recognise only the
    real-file layer.

    Moving the switch from job to step (or vice versa) is equivalent for the behaviour under
    test; a detector that recognises only one layer would report red on a correct change, and a
    gate that falsely goes red gets switched off sooner or later.
    """
    layers: dict[str, dict[str, Any]] = {
        "workflow": {},
        "job": {},
        "step": {"run": "uv run pytest -m baseline_data"},
    }
    layers[scope]["env"] = {_SWITCH: "1"}

    env = _effective_env(layers["workflow"], layers["job"], layers["step"])

    assert env.get(_SWITCH) == "1"


def test_the_gate_reader_lookup_can_fail_positive_control(tmp_path: Path) -> None:
    """Positive control: the same-name consistency check fails because "the gate does not read it",
    rather than going green as soon as the name appears in the file.

    The switch name is deliberately put in a **docstring** -- a whole-file grep would let it
    through, while the AST looks only at literals in the function body, so it must report
    missing here.
    """
    fake = tmp_path / "conftest.py"
    fake.write_text(
        f'def pytest_runtest_setup(item: object) -> None:\n    """提到 {_SWITCH} 但没读它。"""\n'
        "    return None\n",
        encoding="utf-8",
    )

    assert _SWITCH not in _gate_string_literals(fake)


def test_the_strict_branch_itself_is_covered_elsewhere_positive_control() -> None:
    """Positive control: the env line asserted by this file is meaningful because the read end is
    already covered in two places -- referenced, not duplicated.

    These two tests are the executable evidence of "strict => an auth failure still blows up".
    Delete or rename them and the workflow line this ticket adds degrades into an environment
    variable nobody has verified, so they are pinned here.
    """
    wm55 = importlib.import_module("tests.probes.test_qs_wm55")
    e1nu19 = importlib.import_module("tests.probes.test_qs_e1nu_19")

    assert callable(getattr(wm55, "test_the_ci_canary_opts_out_of_the_courtesy", None)), (
        "the strict control test on the conftest side is gone (qs-wm55 / #637)"
    )
    assert callable(
        getattr(e1nu19, "test_the_ci_canary_opts_out_of_the_courtesy_positive_control", None)
    ), "the strict control test on the replay golden side is gone (qs-e1nu.19 / #642)"
    # The ticket's AC puts "CI goes red" and "the message is redacted" in one sentence, and
    # this env line is exactly what brings that raw exception into the CI log for the first
    # time: the 401 HTTPError message carries the full URL, and the URL carries the api_token.
    assert callable(getattr(wm55, "test_a_rejected_key_never_reaches_the_error_text", None)), (
        "the credential-redaction control test is gone -- strict would send the raw exception into the CI log (qs-wm55 / #637)"
    )
