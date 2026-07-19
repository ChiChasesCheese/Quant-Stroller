"""Cross-platform coordination — findings → beads tickets (injectable runner)."""

from __future__ import annotations

import json

from quant.review.coord import file_findings
from quant.review.models import ReviewFinding


def test_file_findings_creates_bd_tickets_idempotent() -> None:
    calls: list[list[str]] = []
    store: list[dict] = []

    def runner(args: list[str]) -> str:
        calls.append(list(args))
        if args[:2] == ["list", "--json"]:
            return json.dumps(store)
        if args[0] == "create":
            title = args[1]
            tid = f"qs-{len(store) + 1}"
            store.append({"id": tid, "title": title})
            return tid
        raise AssertionError(args)

    findings = [
        ReviewFinding(
            finding_id="deadbeef0001",
            pr=42,
            source="bugbot",
            severity="blocker",
            category="correctness",
            title="None dereference",
            body="fix None check",
            path="src/quant/foo/bar.py",
            line=17,
            author="cursor[bot]",
        )
    ]
    ids1 = file_findings(findings, runner=runner, module="web")
    ids2 = file_findings(findings, runner=runner, module="web")
    assert ids1 == ids2 == ["qs-1"]
    assert len(store) == 1
    create_calls = [c for c in calls if c and c[0] == "create"]
    assert len(create_calls) == 1
    assert "--external-ref" in create_calls[0]
    assert "review:pr-42:deadbeef0001" in create_calls[0]
    assert "deadbeef0001" in store[0]["title"]


def test_file_findings_skips_nits() -> None:
    calls: list[list[str]] = []

    def runner(args: list[str]) -> str:
        calls.append(list(args))
        if args[:2] == ["list", "--json"]:
            return "[]"
        raise AssertionError(f"nits must not create tickets: {args}")

    findings = [
        ReviewFinding(
            finding_id="nit0001",
            pr=7,
            source="human",
            severity="nit",
            category="other",
            title="Style nit",
            body="nit: prefer single quotes",
            path="src/quant/foo.py",
            line=1,
            author="alice",
        )
    ]
    assert file_findings(findings, runner=runner) == []
    assert calls == [["list", "--json"]]
