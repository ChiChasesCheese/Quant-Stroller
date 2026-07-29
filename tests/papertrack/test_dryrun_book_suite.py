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

**Resolved finding (qs-n5ud -> qs-3qyx):** wiring the REAL ``overnight_etf`` book into the
certification path — for the first time, since the old suite only ever built synthetic
close-only specs — immediately turned up a data problem the synthetic probes could never
reach: on this local ``.baseline_cache``, ``open`` and ``close`` disagreed on adjustment basis
for SPY/QQQ/IWM/DIA (mean overnight return +1.2%..+3.3%/DAY — a phantom-dividend artifact,
compounding to an exploding qty/equity over the sweep). Root cause (qs-3qyx): the vendor-side
bug was already fixed upstream (commit ``8423f164``, ``EODHDEODSource(adjusted=True)`` now
rescales ``open``/``high``/``low`` onto the ``adjusted_close`` basis) — but ``.baseline_cache``
is filled incrementally (``ensure_remote_baseline``/``load_bars`` only fetch missing head/tail
date ranges) so the historical rows fetched *before* that fix were never rewritten. Rebuilding
the four tickers' cache through the already-fixed source resolved it; ``audit_bars`` now has a
permanent ``ohlc_basis_consistency`` check (qs-3qyx) so a future staleness/regression of this
shape is caught at the data-audit entry point rather than surfacing here as a residual-sweep
finding. ``RESIDUAL_ABS_FLOOR``/``RESIDUAL_VS_COST`` were not touched by this fix.

**New finding, still open (qs-3qyx, follow-up ticket filed):** with the phantom-dividend bug
gone, ``overnight_etf`` still trips ``_check_self_consistency`` on a DIFFERENT axis — residual
drifts 32% of the worst-case trading cost across the 0/5/15bps sweep (25% cap). All four
synthetic sleeves and ``us_diversified`` — every one of them ``Schedule.monthly()`` — pass
clean; ``overnight_etf`` is the only ``Schedule.daily()`` spec this check has ever run against
a real registered book. ``RESIDUAL_VS_COST``/``RESIDUAL_ABS_FLOOR`` were calibrated only against
monthly cadence, so this looks like a cadence dependency (daily rebalancing compounds the
already-acknowledged "linear bps cost vs. compounding equity path" second-order effect ~20x
faster than monthly does — 250 marks/yr vs ~12), not a new data bug — but that is exactly the
kind of near-miss the ticket's own hard rule says not to reason away by adjusting a threshold.
See ``_KNOWN_FINDINGS["overnight_etf"]`` below for the numbers and the follow-up ticket.
"""

from __future__ import annotations

import pytest

from quant.papertrack.books import BOOK_REGISTRY
from research.dryrun_book_suite import CACHE, SLEEVE_UNIVERSE, _run_registry_book, _run_suite, main


def _missing_cache_tickers() -> list[str]:
    """Every ticker this suite actually reads that has no ``bars.csv`` in the local
    ``.baseline_cache`` yet: the fixed 20-name ``SLEEVE_UNIVERSE`` the synthetic sleeve probes
    share, plus each ``BOOK_REGISTRY`` book's own declared universe (mirrors the precise
    per-ticker probe ``tests/experiment/test_replay_decisions_golden.py``'s
    ``_baseline_cache_ready()`` already uses, rather than reinventing a third pattern).

    The old probe (``CACHE.exists() and any(CACHE.iterdir())``) only asked "is the directory
    non-empty" — fooled by a *partial* fill. A full, unscoped ``uv run pytest -q`` run can
    provision ``.baseline_cache`` incrementally as unrelated tests run (some call
    ``ensure_remote_baseline()`` for THEIR OWN symbols), so by the time this file's tests run
    the cache directory holds e.g. only ``BOOK_REGISTRY``'s own tickers (VZ/AMZN/SPY/...) with
    none of ``SLEEVE_UNIVERSE`` present — non-empty, but still not what ``_run_suite`` needs,
    which still hits its "no baseline data" path (qs-rueg)."""
    missing: list[str] = []
    for code in SLEEVE_UNIVERSE:
        if not (CACHE / code / "1d" / "bars.csv").exists():
            missing.append(code)
    for factory in BOOK_REGISTRY.values():
        for code in factory().universe:
            if code not in missing and not (CACHE / code / "1d" / "bars.csv").exists():
                missing.append(code)
    return missing


_CACHE_MISSING = _missing_cache_tickers()

#: Only the tests that actually replay real cached bars need this — ``TestMainExitCodeWiring``
#: and the registry-not-empty check are pure structure/unit tests and should still run (and
#: still catch a real regression) on a CI box with no baseline cache provisioned.
needs_baseline_cache = pytest.mark.skipif(
    bool(_CACHE_MISSING),
    reason=(
        "`.baseline_cache/us/stock` missing tickers this suite needs "
        f"({len(_CACHE_MISSING)}): {', '.join(_CACHE_MISSING)} — see tests/data/test_provision.py"
    ),
)

#: Findings already diagnosed and written up — keyed by the ``BOOK_REGISTRY`` name the problem
#: string starts with (``_check_self_consistency`` always formats problems as
#: ``f"{name}: ..."``). NOT a threshold change, NOT a fix: a book/problem pair moves from
#: "unexplained failure" to "documented, xfail'd" only once it has a written diagnosis a human
#: can point to. The one entry this held before qs-3qyx (``overnight_etf``, qs-n5ud: the
#: ``.baseline_cache`` open/close basis mismatch) was removed once the underlying data was fixed
#: and the xfail started passing clean — see the module docstring above. It was replaced by a
#: DIFFERENT finding the fix then exposed (below), not reopened for the same reason.
_KNOWN_FINDINGS: dict[str, str] = {
    "overnight_etf": (
        "qs-3qyx -> qs-5lya: residual drifts 32% of worst-case trading cost across the "
        "0/5/15bps sweep (RESIDUAL_VS_COST=0.25 cap; residual values [-0.00293, 0.10174, "
        "-0.04626], spread 0.14800 vs worst_trading 0.46554) — NOT the .baseline_cache basis "
        "bug (that is fixed; every synthetic sleeve + us_diversified pass clean). Cadence "
        "dependency, not (yet) a proven data/strategy bug: overnight_etf is the only "
        "Schedule.daily() spec ever run through this check — every other spec here is "
        "Schedule.monthly(), and RESIDUAL_VS_COST/RESIDUAL_ABS_FLOOR were calibrated only "
        "against that cadence. Follow-up qs-5lya either makes the check cadence-aware or "
        "proves this is a genuine cost-path effect of overnight_etf's momentum gate — "
        "RESIDUAL_VS_COST/RESIDUAL_ABS_FLOOR stay untouched here either way. Remove this entry "
        "once qs-5lya lands (whichever way it resolves) and the xfail either goes clean or gets "
        "explicitly re-diagnosed."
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
