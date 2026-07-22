"""Expected-check-appeared guard (qs-cdk7 item 4).

2026-07-21 produced three distinct CI-invisibility incidents in one day: (a) a
``[skip ci]``-style directive leaking into a squash body silently suppressed
main CI, (b) a path-filter-matching push scheduled **zero** Actions
check-suites, (c) an 8-minute repo-wide dispatch stall where a conflicting PR
showed "no checks" — indistinguishable, in the GitHub UI, from "no checks
*yet*". That ambiguity is the actual danger: a genuinely broken dispatch looks
identical to a check that simply hasn't started, so agents kept re-waiting on
nothing.

This module answers one question for a given PR: has an *expected* check-suite
(by name, e.g. ``"lint · type · test"``) shown up, and if not, why not —

- ``DISPATCHED``       — at least one expected check-run is present (may still
  be queued/in-progress; completion is :mod:`quant.review.merge`'s job, not
  this module's).
- ``PENDING``          — nothing yet, but we're still inside the timeout
  window and the PR looks mergeable — keep waiting.
- ``CONFLICTING``      — ``mergeable_state`` is dirty/blocked. GitHub *can*
  still dispatch pull_request-triggered workflows on a conflicting head ref,
  but a real merge conflict is a plausible independent explanation for "no
  checks" and must be ruled out (rebase) before escalating as an infra
  failure — this is exactly the qs-6b3 #462 confusion above.
  Reported immediately, independent of elapsed time.
- ``NEVER_DISPATCHED`` — timeout elapsed, PR is mergeable, still nothing.
  This is the real alert: CI was never scheduled.

Same package-decoupling rule as the rest of ``quant.review``: stdlib-only top
level, no imports outside ``quant.review.*`` (see ``test_review_module.py``),
so this is usable standalone (``uv run python -m quant.review check-guard``)
without a full ``quant`` extras sync.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from quant.review.gh import Fetcher, _gh_api

#: mergeable_state values (GitHub REST) that plausibly explain missing checks
#: independent of any CI-infra problem. "behind" is deliberately excluded —
#: without branch protection it rarely surfaces and conflating it here would
#: mask a real dispatch stall on an otherwise-mergeable PR.
_CONFLICTING_STATES = frozenset({"dirty", "blocked"})

DEFAULT_EXPECTED_CHECKS: tuple[str, ...] = ("lint · type · test",)
DEFAULT_TIMEOUT_MINUTES = 10.0
DEFAULT_POLL_SECONDS = 20.0


class DispatchStatus(StrEnum):
    DISPATCHED = "dispatched"
    PENDING = "pending"
    CONFLICTING = "conflicting"
    NEVER_DISPATCHED = "never_dispatched"


@dataclass(frozen=True)
class CheckGuardResult:
    pr: int
    status: DispatchStatus
    elapsed_minutes: float
    timeout_minutes: float
    mergeable_state: str
    seen_checks: tuple[str, ...]
    expected: tuple[str, ...]
    message: str

    @property
    def is_alert(self) -> bool:
        """True iff this result should fail a CI-guard script (never-dispatched only).

        ``CONFLICTING`` is non-zero-exit-worthy too (see :func:`exit_code`) but is a
        *different* actionable state (rebase) — not the "CI infra is broken" alert.
        """
        return self.status is DispatchStatus.NEVER_DISPATCHED

    def to_dict(self) -> dict[str, Any]:
        return {
            "pr": self.pr,
            "status": self.status.value,
            "elapsed_minutes": round(self.elapsed_minutes, 2),
            "timeout_minutes": self.timeout_minutes,
            "mergeable_state": self.mergeable_state,
            "seen_checks": list(self.seen_checks),
            "expected": list(self.expected),
            "message": self.message,
        }


def exit_code(result: CheckGuardResult) -> int:
    """0 = OK (dispatched or still within the pending window); 1 = never-dispatched
    alert; 2 = conflicting (actionable, but not a CI-infra alert)."""
    if result.status in (DispatchStatus.DISPATCHED, DispatchStatus.PENDING):
        return 0
    if result.status is DispatchStatus.NEVER_DISPATCHED:
        return 1
    return 2


def _fetch_pr_dispatch_state(
    pr: int, *, repo: str | None, fetch: Fetcher
) -> tuple[str, tuple[str, ...]]:
    """Return ``(mergeable_state, seen_check_names)`` for the PR's head commit."""
    owner_repo = repo or "{owner}/{repo}"
    base = f"repos/{owner_repo}/pulls/{pr}"
    pr_data = fetch(base)
    mergeable_state = str(pr_data.get("mergeable_state") or "unknown")
    head_sha = str(pr_data.get("head", {}).get("sha") or "")
    if not head_sha:
        return mergeable_state, ()
    checks_raw = fetch(f"repos/{owner_repo}/commits/{head_sha}/check-runs?per_page=100")
    runs = (checks_raw.get("check_runs") or []) if isinstance(checks_raw, dict) else checks_raw
    seen = sorted({str(r.get("name")) for r in runs if isinstance(r, dict) and r.get("name")})
    return mergeable_state, tuple(seen)


def evaluate_dispatch(
    pr: int,
    *,
    expected: tuple[str, ...] = DEFAULT_EXPECTED_CHECKS,
    elapsed_minutes: float,
    timeout_minutes: float = DEFAULT_TIMEOUT_MINUTES,
    repo: str | None = None,
    fetcher: Fetcher | None = None,
) -> CheckGuardResult:
    """Single-shot evaluation: has any of ``expected`` shown up in check-runs yet?

    ``elapsed_minutes`` is caller-supplied (not wall-clock read internally) so this
    is trivially unit-testable — see :func:`wait_for_dispatch` for the polling loop
    that supplies real elapsed time.
    """
    fetch = fetcher or _gh_api
    mergeable_state, seen = _fetch_pr_dispatch_state(pr, repo=repo, fetch=fetch)
    dispatched = any(name in seen for name in expected)

    if dispatched:
        status = DispatchStatus.DISPATCHED
        message = f"OK: expected check(s) {list(expected)} present in {list(seen)}"
    elif mergeable_state in _CONFLICTING_STATES:
        status = DispatchStatus.CONFLICTING
        message = (
            f"PR #{pr} mergeable_state={mergeable_state!r} — merge conflict/blocked. "
            "This can independently explain 'no checks' (rebase and re-check) — "
            "rule it out before treating this as a CI-dispatch failure."
        )
    elif elapsed_minutes >= timeout_minutes:
        status = DispatchStatus.NEVER_DISPATCHED
        message = (
            f"ALERT: none of expected checks {list(expected)} appeared for PR #{pr} after "
            f"{elapsed_minutes:.1f}min (timeout {timeout_minutes:.1f}min); "
            f"mergeable_state={mergeable_state!r} (not conflicting) — CI was likely never "
            "scheduled ([skip ci] leak / path-filter miss / dispatch stall). Check the "
            "Actions tab and `scripts/fornax_gha_runner.sh status`."
        )
    else:
        status = DispatchStatus.PENDING
        message = (
            f"waiting: {elapsed_minutes:.1f}/{timeout_minutes:.1f}min elapsed, "
            f"no expected check yet (mergeable_state={mergeable_state!r})"
        )

    return CheckGuardResult(
        pr=pr,
        status=status,
        elapsed_minutes=elapsed_minutes,
        timeout_minutes=timeout_minutes,
        mergeable_state=mergeable_state,
        seen_checks=seen,
        expected=tuple(expected),
        message=message,
    )


def wait_for_dispatch(
    pr: int,
    *,
    expected: tuple[str, ...] = DEFAULT_EXPECTED_CHECKS,
    timeout_minutes: float = DEFAULT_TIMEOUT_MINUTES,
    poll_seconds: float = DEFAULT_POLL_SECONDS,
    repo: str | None = None,
    fetcher: Fetcher | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    on_poll: Callable[[CheckGuardResult], None] | None = None,
) -> CheckGuardResult:
    """Block, polling every ``poll_seconds``, until dispatch resolves or times out.

    Returns as soon as the status stops being ``PENDING`` (dispatched, conflicting,
    or the timeout has elapsed with nothing seen). ``clock``/``sleep`` are injectable
    so tests run instantly with a fake clock — no real ``time.sleep``.
    """
    start = clock()
    while True:
        elapsed_minutes = (clock() - start) / 60.0
        result = evaluate_dispatch(
            pr,
            expected=expected,
            elapsed_minutes=elapsed_minutes,
            timeout_minutes=timeout_minutes,
            repo=repo,
            fetcher=fetcher,
        )
        if on_poll is not None:
            on_poll(result)
        if result.status is not DispatchStatus.PENDING:
            return result
        sleep(poll_seconds)
