"""Expected-check-appeared guard — injectable Fetcher + fake clock (no network, no sleep)."""

from __future__ import annotations

from typing import Any

import pytest

from quant.review.check_guard import (
    DispatchStatus,
    evaluate_dispatch,
    exit_code,
    wait_for_dispatch,
)


def _fetcher(*, mergeable_state: str, head_sha: str | None, check_names: list[str]) -> Any:
    calls: list[str] = []

    def fetch(path: str) -> Any:
        calls.append(path)
        if path.endswith("/pulls/9"):
            head = {"sha": head_sha} if head_sha else {}
            return {"mergeable_state": mergeable_state, "head": head}
        if "check-runs" in path:
            return {"check_runs": [{"name": n} for n in check_names]}
        raise AssertionError(f"unexpected path: {path}")

    fetch.calls = calls  # type: ignore[attr-defined]
    return fetch


def test_dispatched_when_expected_check_present() -> None:
    fetch = _fetcher(mergeable_state="clean", head_sha="abc", check_names=["lint · type · test"])
    result = evaluate_dispatch(
        9,
        expected=("lint · type · test",),
        elapsed_minutes=1.0,
        timeout_minutes=10.0,
        repo="acme/quant",
        fetcher=fetch,
    )
    assert result.status is DispatchStatus.DISPATCHED
    assert exit_code(result) == 0
    assert "OK" in result.message


def test_pending_before_timeout_with_no_checks_seen() -> None:
    fetch = _fetcher(mergeable_state="clean", head_sha="abc", check_names=[])
    result = evaluate_dispatch(
        9,
        elapsed_minutes=2.0,
        timeout_minutes=10.0,
        repo="acme/quant",
        fetcher=fetch,
    )
    assert result.status is DispatchStatus.PENDING
    assert exit_code(result) == 0


def test_never_dispatched_after_timeout_when_mergeable() -> None:
    fetch = _fetcher(mergeable_state="clean", head_sha="abc", check_names=[])
    result = evaluate_dispatch(
        9,
        elapsed_minutes=11.0,
        timeout_minutes=10.0,
        repo="acme/quant",
        fetcher=fetch,
    )
    assert result.status is DispatchStatus.NEVER_DISPATCHED
    assert result.is_alert
    assert exit_code(result) == 1
    assert "ALERT" in result.message


def test_conflicting_reported_immediately_even_before_timeout() -> None:
    fetch = _fetcher(mergeable_state="dirty", head_sha="abc", check_names=[])
    result = evaluate_dispatch(
        9,
        elapsed_minutes=1.0,
        timeout_minutes=10.0,
        repo="acme/quant",
        fetcher=fetch,
    )
    assert result.status is DispatchStatus.CONFLICTING
    assert not result.is_alert
    assert exit_code(result) == 2


def test_conflicting_takes_precedence_over_never_dispatched_after_timeout() -> None:
    """The qs-6b3 #462 confusion: a dirty PR past the timeout is still 'conflicting',
    not 'never_dispatched' — the merge conflict is the more specific diagnosis."""
    fetch = _fetcher(mergeable_state="blocked", head_sha="abc", check_names=[])
    result = evaluate_dispatch(
        9,
        elapsed_minutes=99.0,
        timeout_minutes=10.0,
        repo="acme/quant",
        fetcher=fetch,
    )
    assert result.status is DispatchStatus.CONFLICTING


def test_missing_head_sha_treated_as_no_checks_seen_yet() -> None:
    fetch = _fetcher(mergeable_state="unknown", head_sha=None, check_names=[])
    result = evaluate_dispatch(
        9,
        elapsed_minutes=1.0,
        timeout_minutes=10.0,
        repo="acme/quant",
        fetcher=fetch,
    )
    assert result.status is DispatchStatus.PENDING
    assert result.seen_checks == ()


def test_wait_for_dispatch_polls_then_stops_once_dispatched() -> None:
    """Fake clock/sleep — the polling loop must never call real time.sleep in tests."""
    poll_count = 0

    def fetch(path: str) -> Any:
        nonlocal poll_count
        if path.endswith("/pulls/9"):
            return {"mergeable_state": "clean", "head": {"sha": "abc"}}
        if "check-runs" in path:
            poll_count += 1
            # dispatched only on the 3rd poll
            names = ["lint · type · test"] if poll_count >= 3 else []
            return {"check_runs": [{"name": n} for n in names]}
        raise AssertionError(path)

    clock_ticks = iter([0.0, 0.0, 60.0, 120.0, 180.0, 240.0])
    sleeps: list[float] = []

    result = wait_for_dispatch(
        9,
        timeout_minutes=10.0,
        poll_seconds=20.0,
        repo="acme/quant",
        fetcher=fetch,
        clock=lambda: next(clock_ticks),
        sleep=sleeps.append,
    )

    assert result.status is DispatchStatus.DISPATCHED
    assert poll_count == 3
    assert len(sleeps) == 2  # slept between poll 1→2 and 2→3, not after the final poll


def test_wait_for_dispatch_times_out_when_nothing_ever_appears() -> None:
    def fetch(path: str) -> Any:
        if path.endswith("/pulls/9"):
            return {"mergeable_state": "clean", "head": {"sha": "abc"}}
        if "check-runs" in path:
            return {"check_runs": []}
        raise AssertionError(path)

    # clock jumps straight past the timeout on the second read
    clock_ticks = iter([0.0, 0.0, 700.0])  # 700s = 11.67min > 10min timeout

    result = wait_for_dispatch(
        9,
        timeout_minutes=10.0,
        poll_seconds=20.0,
        repo="acme/quant",
        fetcher=fetch,
        clock=lambda: next(clock_ticks),
        sleep=lambda _s: None,
    )

    assert result.status is DispatchStatus.NEVER_DISPATCHED
    assert exit_code(result) == 1


def test_wait_for_dispatch_invokes_on_poll_callback() -> None:
    seen: list[DispatchStatus] = []

    def fetch(path: str) -> Any:
        if path.endswith("/pulls/9"):
            return {"mergeable_state": "clean", "head": {"sha": "abc"}}
        return {"check_runs": [{"name": "lint · type · test"}]}

    result = wait_for_dispatch(
        9,
        repo="acme/quant",
        fetcher=fetch,
        clock=iter([0.0, 0.0]).__next__,
        sleep=lambda _s: pytest.fail("should not sleep — dispatched on first poll"),
        on_poll=seen.append,
    )
    assert result.status is DispatchStatus.DISPATCHED
    assert seen == [result]
