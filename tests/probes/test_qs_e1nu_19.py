"""Provision fallback of the replay golden file: a 401 no longer ERRORs, but the fallback is too
broad (qs-e1nu.19).

**File name**: the gate's mapping `quant.probes.probe_path` only replaces `-` with `_` and
keeps the dot as-is -- `qs-e1nu.19` maps to `tests/probes/test_qs_e1nu.19.py`, which pytest
**cannot collect** (measured: `ModuleNotFoundError: No module named 'test_qs_e1nu'`; a module
name cannot contain a dot). This ticket is a `task`, not a `bug`, and the gate only gates bugs
(`test_only_bugs_are_gated`), so a collectable `test_qs_e1nu_19.py` is used here. **One item
left for upstream**: if a *bug* ticket with a dotted id ever appears, that gate will demand a
file name that cannot be loaded into pytest -- that is a defect of `probe_path` itself, outside
this ticket's scope.

## Original claim: falsified

The ticket's claim is "the docstring of `tests/experiment/test_replay_decisions_golden.py`
says SKIP when provisioning is impossible, but on an EODHD 401 it actually ERRORs".
**Measured on this machine (the .env holds the dead key of qs-08h7) it is now 2 skipped / 0
error** -- the claim does not hold on current main.

The mechanism can be traced, and it is **a product of inheritance**: when W2/W3 observed the
ERROR, the shape in which the 401 escaped from provision was `requests.HTTPError`, which
inherits from `OSError` and is **not** a `RuntimeError`, so it passed through this file's
`except RuntimeError` and fell outside the fixture -- a non-`Skipped` exception escaping from a
module-level autouse fixture is an ERROR. #637 (qs-wm55) changed 401/403 to raise
`BaselineAuthError`, which **happens to** inherit from `RuntimeError` -- so the fallback in this
file, which never mentioned it, caught it in passing. #637's diff did not touch this file by a
single line (`git show f4046015 --stat`).

## The still-living defect: the fallback is broader than what it should handle

`except RuntimeError` cannot tell apart two things that must be treated differently:

* "the environment cannot supply" (no key / key rejected) -- should skip;
* "the data or the code is broken" -- must **blow up loudly**.

And `RuntimeError` covers both: `RawUnavailableError` is a ready-made non-auth `RuntimeError`
in the repo (`quant.data.sources.raw_src`). The docstring of `BaselineAuthError` in
`provision.py` already wrote this boundary down -- "an exception that 'counts as everything'
would let a broken baseline be silently skipped, which is worse than the ERROR it replaces" --
and this file is exactly that "counts as everything" call site: it received a **type** built
specifically for routing, and never read it once.

Two claims (red when the ticket was filed, turned green in this ticket's fix, and the
`xfail(strict=True)` was removed with it -- the red version is in the commit history; they are
from then on permanent regression guards):

1. A non-auth provisioning failure must keep raising and must not be swallowed into a skip;
2. When the key is rejected, the skip reason must point to qs-08h7 (the ticket for rotating the
   key), in the same wording as the gate in `tests/conftest.py` -- this file's docstring calls
   itself "same convention as the ``baseline_data`` marker", yet the message at filing time
   carried no such lead.

The probe has zero network: it plants a 401 response at the `requests.get` seam, lets the
**real** provision path run end to end (real `EODHDEODSource` -> real `load_bars` -> real
`ensure_remote_baseline`), then takes **the function body of the golden file's own fixture**
and runs it, asking what it lets out. The key used is a fake string made up by the probe.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlencode

import pytest
import requests

from quant.config import settings
from quant.data.provision import BaselineAuthError
from quant.data.sources.raw_src import RawUnavailableError
from tests.experiment import test_replay_decisions_golden as golden

#: Credential string made up by the probe itself -- no real key appears anywhere in this file.
_PROBE_KEY = "probe-key-e1nu19-not-a-real-credential"


@pytest.fixture(autouse=True)
def _leave_no_settings_behind() -> Iterator[None]:
    """`settings()` is lru_cached: clear after setenv and **clear once more after the run**, so as
    not to
    leave the later tests a mute landmine of "what is read depends on execution order"
    (repo rule, the same as qs-wm55 re-review F6)."""
    yield
    settings.cache_clear()


def _fixture_body() -> Callable[[], None]:
    """The **function body** of that module-scoped autouse fixture of the golden file.

    pytest 9 wraps a fixture into a `FixtureFunctionDefinition` (calling it directly errors),
    and 8.x has the original function with a marker. Both shapes are recognised, and if
    neither works it is returned as-is -- a version detail should not turn a claim into a false
    green.
    """
    fixture: Any = golden._ensure_baseline_cache
    getter = getattr(fixture, "_get_wrapped_function", None)
    if callable(getter):
        return cast(Callable[[], None], getter())
    return cast(Callable[[], None], getattr(fixture, "__wrapped__", fixture))


def _fake_401(url: str, params: dict[str, Any]) -> requests.Response:
    """A 401 response of realistic shape: the message of `raise_for_status()` is composed from
    status/reason/url.
    """
    resp = requests.Response()
    resp.status_code = 401
    resp.reason = "Unauthorized"
    resp.url = f"{url}?{urlencode(params)}"
    return resp


def _cold_cache_with_a_key(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Key present, cache empty -- so the fixture necessarily reaches the provision step.

    The cache must point at an empty tmp: `load_bars` is cache-first, and a populated
    `.baseline_cache` on a dev machine would make `_baseline_cache_ready()` return True
    straight away, and the probe would be measuring something else (the lesson of qs-ge8a).
    """
    monkeypatch.setenv("EODHD_API_KEY", _PROBE_KEY)
    monkeypatch.setenv("QUANT_DATA_CACHE", str(tmp_path / "empty_cache"))
    settings.cache_clear()


def _wire_401(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The machine this ticket describes: a key already rejected by the vendor sits in .env."""
    _cold_cache_with_a_key(monkeypatch, tmp_path)

    def _no_network(url: str, **kwargs: Any) -> requests.Response:
        return _fake_401(url, dict(kwargs.get("params") or {}))

    monkeypatch.setattr(requests, "get", _no_network)


# --------------------------------------------------------------------------------------
# Claims (turned green in this ticket's fix, xfail removed with it -- the red version is in the
# commit history; a regression guard from then on)
# --------------------------------------------------------------------------------------


def test_a_non_auth_provisioning_failure_still_fails_loudly(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Claim 1: only "cannot be supplied" should skip; broken data/code must keep blowing up.

    Injects `RawUnavailableError` -- a ready-made **non-auth** `RuntimeError` in the repo. What
    matters is its **shape** (a failure that is not a credential problem yet is still a
    `RuntimeError` escaping from provision), and a bare `except RuntimeError` cannot see this
    difference: it translates a real fault into a green skip line, so the golden comparison is
    silently skipped, and that comparison is the entire reason this file exists.
    """
    _cold_cache_with_a_key(monkeypatch, tmp_path)

    def _boom(*_a: Any, **_kw: Any) -> Path:
        raise RawUnavailableError("raw bars unavailable off-fornax")

    monkeypatch.setattr("quant.data.provision.ensure_remote_baseline", _boom)

    # `Skipped` inherits from `BaseException` and `pytest.raises` will not catch it -- let it escape
    # and **this
    # probe itself** is recorded as skipped, while xfail does not count a skip as red. A probe that
    # can turn
    # itself into a skip is a mute probe (the failure mode of qs-ge8a in a new coat), so it is
    # translated into a failure on the spot here.
    try:
        with pytest.raises(RawUnavailableError):
            _fixture_body()()
    except pytest.skip.Exception as exc:
        pytest.fail(
            f"a non-auth provisioning failure was swallowed into a skip, silently skipping the golden comparison: {exc}"
        )


def test_a_rejected_key_points_the_reader_at_the_rotation_ticket(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Claim 2: a rejected key must leave the next step in the skip.

    This file's docstring calls itself the "same convention" as the `baseline_data` gate of
    `tests/conftest.py`, and that gate gives `EODHD key rejected/unentitled (401) — see
    qs-08h7`. Today this one gives a bare "unprovisionable" plus the original exception text --
    a reader who sees it has no lead on what to do. 401 and 403 are also not the same diagnosis
    at this vendor (403 = the plan does not cover it, the key itself is good).
    """
    _wire_401(monkeypatch, tmp_path)

    with pytest.raises(pytest.skip.Exception) as excinfo:
        _fixture_body()()

    assert "qs-08h7" in str(excinfo.value)
    assert "rejected/unentitled" in str(excinfo.value)


# --------------------------------------------------------------------------------------
# Positive controls (green today, must stay green after the fix)
# --------------------------------------------------------------------------------------


def test_a_rejected_key_already_skips_positive_control(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The **falsification record** of the ticket's claim: on current main a 401 is already a skip,
    not an ERROR.

    This one is green today. It is the most important one in this ticket -- without it, the two
    reds above would be read as "a 401 is still an ERROR", whereas the measurement (the dead
    key in .env, `uv run pytest tests/experiment/test_replay_decisions_golden.py`) is 2
    skipped / 0 error. The fix only turns this green from an **inherited coincidence** into a
    **written-down intent**.
    """
    _wire_401(monkeypatch, tmp_path)

    with pytest.raises(pytest.skip.Exception):
        _fixture_body()()


def test_the_missing_key_path_still_skips_positive_control(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Positive control, pinning the side the fix must not break: with **no** key it still skips.

    Narrowing the fallback from `RuntimeError` to `BaselineAuthError` would drop this in
    passing -- with no key, `ensure_remote_baseline` raises a **plain** `RuntimeError`, not the
    auth kind.

    An empty string rather than delenv: the environment layer overrides the dev machine's .env,
    so the probe stays hermetic even on a machine with a real key.
    """
    monkeypatch.setenv("EODHD_API_KEY", "")
    monkeypatch.setenv("QUANT_DATA_CACHE", str(tmp_path / "empty_cache"))
    settings.cache_clear()

    with pytest.raises(pytest.skip.Exception) as excinfo:
        _fixture_body()()

    assert "EODHD_API_KEY" in str(excinfo.value)


def test_the_ci_canary_opts_out_of_the_courtesy_positive_control(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Positive control: under `QUANT_BASELINE_STRICT`, a rejected credential must still **blow up**
    and must not skip.

    The same switch as the gate of `tests/conftest.py` (qs-wm55 / qs-e1nu.15): turning a 401
    into a skip is right for a dev machine and, for that "only dead-key detector", switches the
    alarm off. This file is not in that job's collection scope, so this is inert today -- but if
    the "same convention" were implemented only halfway, it would again create the very kind of
    "the docstring says one thing, the code does another" that this ticket is fixing.
    """
    _wire_401(monkeypatch, tmp_path)
    monkeypatch.setenv("QUANT_BASELINE_STRICT", "1")

    with pytest.raises(BaselineAuthError):
        _fixture_body()()


def test_a_warm_cache_asks_the_vendor_nothing_positive_control(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Positive control: what the probe runs **really is** the fixture's function body, and it is
    not "skip everything".

    With the cache complete it returns None directly -- without this, the several
    `pytest.raises` above could merely be because `_fixture_body()` got something that always
    raises, and then the probe never had the ability to answer correctly.
    """
    monkeypatch.setattr(golden, "_baseline_cache_ready", lambda: True)

    def _must_not_be_called(*_a: Any, **_kw: Any) -> Path:
        raise AssertionError("the vendor must not be touched when the cache is ready")

    monkeypatch.setattr("quant.data.provision.ensure_remote_baseline", _must_not_be_called)

    assert _fixture_body()() is None


def test_the_401_wiring_really_produces_an_auth_error_positive_control(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Positive control: the 401 the probe plants **really does** pass through the real provision
    path and become `BaselineAuthError`.

    Without this, the skips above might be caused by something else (say the empty-cache path
    blowing up first), and the probe would keep measuring something else -- the lesson of
    qs-ge8a.
    """
    _wire_401(monkeypatch, tmp_path)
    from quant.data.provision import ensure_remote_baseline

    with pytest.raises(BaselineAuthError) as excinfo:
        ensure_remote_baseline()

    assert excinfo.value.status == 401
    assert _PROBE_KEY not in str(excinfo.value)


def test_the_exception_shapes_explain_both_the_regression_and_its_repair_positive_control() -> None:
    """Positive control: pin the whole causal chain as executable -- three `issubclass` checks are
    the entire history of this ticket.

    * `requests.HTTPError` is **not** a `RuntimeError` (it inherits from `OSError`) -> before
      #637 a 401 passed through the fallback, the fixture threw a non-`Skipped` exception -> the
      2 ERRORs W2/W3 saw;
    * `BaselineAuthError` **is** a `RuntimeError` -> after #637 the same fallback caught it in
      passing, and this file "got better" without changing a single line;
    * `RawUnavailableError` **is also** a `RuntimeError` and **is not** a `BaselineAuthError`
      -> the same fallback also catches what it should let pass, which is the half not yet
      fixed.

    This one is green today and stays green after the fix: what it records is the type
    relationship, not this file's behaviour. If someone ever takes `BaselineAuthError` off
    `RuntimeError` (it never looked much like a runtime error anyway), the second one goes red
    -- which is exactly the moment to come back and confirm the fix has not regressed into
    coincidence.
    """
    assert not issubclass(requests.HTTPError, RuntimeError)
    assert issubclass(BaselineAuthError, RuntimeError)
    assert issubclass(RawUnavailableError, RuntimeError)
    assert not issubclass(RawUnavailableError, BaselineAuthError)


def test_a_fixture_that_raises_anything_else_is_an_error_positive_control() -> None:
    """Positive control, pinning the skip / ERROR criterion itself: what `pytest.skip()` raises is
    `Skipped`,
    which inherits from `BaseException` and not `Exception` -- so the `except RuntimeError` in the
    fixture will not swallow it by mistake, while any **other** exception escaping from the
    fixture is an ERROR.

    The opposition between all the `pytest.raises(pytest.skip.Exception)` and
    `pytest.raises(RawUnavailableError)` above rests entirely on this one; if not written down
    it is only a comment.
    """
    assert issubclass(pytest.skip.Exception, BaseException)
    assert not issubclass(pytest.skip.Exception, Exception)
    assert not issubclass(RawUnavailableError, pytest.skip.Exception)
