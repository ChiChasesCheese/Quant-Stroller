"""``python -m quant.review check-guard`` exit codes — monkeypatch wait_for_dispatch."""

from __future__ import annotations

from quant.review.__main__ import main as review_main
from quant.review.check_guard import CheckGuardResult, DispatchStatus


def _result(status: DispatchStatus) -> CheckGuardResult:
    return CheckGuardResult(
        pr=9,
        status=status,
        elapsed_minutes=1.0,
        timeout_minutes=10.0,
        mergeable_state="clean" if status is not DispatchStatus.CONFLICTING else "dirty",
        seen_checks=(),
        expected=("lint · type · test",),
        message=f"stub: {status.value}",
    )


def test_check_guard_cli_exit_zero_when_dispatched(monkeypatch) -> None:
    monkeypatch.setattr(
        "quant.review.__main__.wait_for_dispatch",
        lambda *a, **kw: _result(DispatchStatus.DISPATCHED),
    )
    assert review_main(["check-guard", "--pr", "9", "--json"]) == 0


def test_check_guard_cli_exit_one_when_never_dispatched(monkeypatch) -> None:
    monkeypatch.setattr(
        "quant.review.__main__.wait_for_dispatch",
        lambda *a, **kw: _result(DispatchStatus.NEVER_DISPATCHED),
    )
    assert review_main(["check-guard", "--pr", "9"]) == 1


def test_check_guard_cli_exit_two_when_conflicting(monkeypatch) -> None:
    monkeypatch.setattr(
        "quant.review.__main__.wait_for_dispatch",
        lambda *a, **kw: _result(DispatchStatus.CONFLICTING),
    )
    assert review_main(["check-guard", "--pr", "9"]) == 2


def test_check_guard_cli_forwards_repeatable_check_flag(monkeypatch) -> None:
    captured: dict = {}

    def fake_wait(pr, *, expected, timeout_minutes, poll_seconds, repo):
        captured["expected"] = expected
        return _result(DispatchStatus.DISPATCHED)

    monkeypatch.setattr("quant.review.__main__.wait_for_dispatch", fake_wait)
    review_main(
        [
            "check-guard",
            "--pr",
            "9",
            "--check",
            "lint · type · test",
            "--check",
            "docs",
        ]
    )
    assert captured["expected"] == ("lint · type · test", "docs")
