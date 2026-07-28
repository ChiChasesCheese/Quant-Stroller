"""dry-run book suite — BOOK_REGISTRY runs the certification path (qs-n5ud).

Before this ticket ``research/dryrun_book_suite.py`` only ever built ad-hoc ``BookSpec``s by
hand (``_run``), bypassing both ``BOOK_REGISTRY`` and ``certify_book``: the dry-run gate and
the one thing that actually gates a live book (``certify_tradable``) never touched the same
code. ``certify_book`` had exactly one production caller (``scripts/ib_overnight_node.py``) —
a seal guarding a single script is not much of a seal.

This suite parametrizes over ``BOOK_REGISTRY`` itself — the same pattern as
``tests/strategy/test_contract_is_universal.py`` — so a book registered tomorrow is covered
here without anyone remembering to add a line. The four synthetic sleeves
(``_momentum``/``_reversal``/``_lowvol``/``_equal``) stay as a slippage-sensitivity probe but
are NOT the certification path and are not covered by this file (they never touch
``BOOK_REGISTRY`` or ``certify_book``).

Hermetic: panels come from the local ``.baseline_cache`` (never the network, never a vendor
key); every test here skips outright when that cache has not been provisioned locally
(``ensure_remote_baseline`` / ``tests/data/test_provision.py``) rather than failing on a
missing fixture.

**Known finding, not a suite bug (qs-n5ud):** wiring the REAL ``overnight_etf`` book into the
certification path — for the first time, since the old suite only ever built synthetic
close-only specs — immediately turns up a data problem the synthetic probes could never
reach: on this local ``.baseline_cache``, ``open`` and ``close`` disagree on adjustment basis
for SPY/QQQ/IWM/DIA (mean overnight return +1.2%..+3.3%/DAY — a phantom-dividend artifact,
compounding to an exploding qty/equity over the sweep). ``research/paper_track_overnight_etf.py``
already documents and works around exactly this failure mode with a bespoke EODHD re-fetch;
the generic cache-only loader here has no such correction. This is a ``.baseline_cache`` data
problem, not a bug in ``overnight_etf_book``/``run_track``/``LiveEngine`` — and per the ticket's
own hard rule, it is reported here (``_KNOWN_FINDINGS`` + ``xfail``), NOT silenced by loosening
``RESIDUAL_ABS_FLOOR``/``RESIDUAL_VS_COST`` (unchanged — see the PR description for the full
diagnosis and a repro). An ``xfail`` that unexpectedly starts passing (data refreshed / the
mismatch fixed) is the signal to remove its entry below.
"""

from __future__ import annotations

import pytest

from quant.papertrack.books import BOOK_REGISTRY
from research.dryrun_book_suite import CACHE, _run_registry_book, _run_suite, main

_CACHE_PRESENT = CACHE.exists() and any(CACHE.iterdir())

#: Only the tests that actually replay real cached bars need this — ``TestMainExitCodeWiring``
#: and the registry-not-empty check are pure structure/unit tests and should still run (and
#: still catch a real regression) on a CI box with no baseline cache provisioned.
needs_baseline_cache = pytest.mark.skipif(
    not _CACHE_PRESENT,
    reason="no .baseline_cache/us/stock provisioned locally — see tests/data/test_provision.py",
)

#: Findings already diagnosed and written up (qs-n5ud PR description) — keyed by the
#: ``BOOK_REGISTRY`` name the problem string starts with (``_check_self_consistency`` always
#: formats problems as ``f"{name}: ..."``). NOT a threshold change, NOT a fix: a book/problem
#: pair moves from "unexplained failure" to "documented, xfail'd" only once it has a written
#: diagnosis a human can point to — see the module docstring above.
_KNOWN_FINDINGS = {
    "overnight_etf": (
        "qs-n5ud: .baseline_cache open/close bases disagree for SPY/QQQ/IWM/DIA on this "
        "window (phantom-dividend overnight return, not an execution-path bug) — see the "
        "module docstring and the PR description for the full diagnosis"
    ),
}


def test_the_registry_is_not_empty() -> None:
    """A registry that silently lost every book would make the parametrized test below vacuous."""
    assert BOOK_REGISTRY
    assert all(callable(f) for f in BOOK_REGISTRY.values())


@needs_baseline_cache
@pytest.mark.parametrize("name", sorted(BOOK_REGISTRY))
def test_every_registered_book_runs_through_certify_book(name: str) -> None:
    """Each registered book must certify AND pass the self-consistency sweep clean.

    ``_run_registry_book`` is exactly the code path ``main()`` runs for this book: certify via
    ``certify_book`` (a book that fails to certify is a real failure here, not a skip — it is
    IN the registry, so it must be tradable by definition), load its own universe/mark_fields
    from the cache, then run the same trading-monotone / residual-stable checks the synthetic
    sleeves get, unchanged. A NEW problem found here is a discovery about the certification
    path, not a bug in this test — see the ticket for what to do with it (never: loosen the
    threshold to make it pass). A problem already written up in ``_KNOWN_FINDINGS`` xfails
    instead of failing, so an unrelated regression in a DIFFERENT book still fails loudly.
    """
    problems: list[str] = []
    ran = _run_registry_book(name, BOOK_REGISTRY[name], problems)
    if not ran and not problems:
        pytest.skip(f"{name}: no cached data for its universe")
    if name in _KNOWN_FINDINGS and problems:
        pytest.xfail(_KNOWN_FINDINGS[name])
    assert not problems, "; ".join(problems)


@needs_baseline_cache
def test_suite_has_no_unexplained_problems() -> None:
    """The whole suite as CI runs it (synthetic probes + BOOK_REGISTRY): zero network access
    throughout (every symbol comes from the same ``.baseline_cache`` this file skips without),
    and every problem it reports must already be a documented finding.

    This is the honest form of "assert exit code 0": a BRAND NEW problem (a different book, a
    genuine regression, an unrelated threshold breach) still fails this test hard. Only the
    exact, already-diagnosed ``_KNOWN_FINDINGS`` entries downgrade a nonzero ``_run_suite()``
    into an ``xfail`` instead of silently passing or silently failing.
    """
    problems = _run_suite()
    unexplained = [p for p in problems if not any(p.startswith(f"{k}:") for k in _KNOWN_FINDINGS)]
    assert not unexplained, "; ".join(unexplained)
    if problems:
        pytest.xfail("only already-documented finding(s): " + "; ".join(problems))


class TestMainExitCodeWiring:
    """``main()``'s int-from-problems wiring, isolated from the (slow) real backtests above via
    monkeypatching ``_run_suite`` — a cheap, always-fast unit test for the one thing ``main()``
    itself is responsible for getting right."""

    def test_no_problems_is_exit_zero(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("research.dryrun_book_suite._run_suite", lambda: [])
        assert main() == 0

    def test_any_problem_is_exit_one(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("research.dryrun_book_suite._run_suite", lambda: ["boom"])
        assert main() == 1
