"""Action plan + cross-agent inbox persistence."""

from __future__ import annotations

from pathlib import Path

import pytest

from quant.review.inbox import load_inbox, write_inbox
from quant.review.models import ReviewFinding
from quant.review.plan import plan_actions


def _findings() -> list[ReviewFinding]:
    return [
        ReviewFinding(
            finding_id="a1",
            pr=42,
            source="bugbot",
            severity="blocker",
            category="correctness",
            title="None dereference",
            body="Potential None dereference in construct()",
            path="src/quant/foo/bar.py",
            line=17,
            author="cursor[bot]",
        ),
        ReviewFinding(
            finding_id="a2",
            pr=42,
            source="human",
            severity="major",
            category="docs",
            title="Missing design link",
            body="This new module needs a link to the design doc.",
            path="docs/guides/foo.md",
            line=3,
            author="alice",
        ),
        ReviewFinding(
            finding_id="a3",
            pr=42,
            source="human",
            severity="minor",
            category="changelog",
            title="Changelog",
            body="Also update the changelog please.",
            path=None,
            line=None,
            author="bob",
        ),
        ReviewFinding(
            finding_id="a4",
            pr=42,
            source="human",
            severity="nit",
            category="other",
            title="Style",
            body="nit: prefer single quotes here",
            path="src/quant/foo/bar.py",
            line=2,
            author="carol",
        ),
    ]


def test_plan_orders_blocker_before_nit_and_skips_nits_by_default() -> None:
    plan = plan_actions(_findings())
    assert plan.pr == 42
    assert plan.open_count == 3  # nit skipped
    assert plan.items[0].finding_id == "a1"
    assert plan.items[0].disposition == "fix"
    assert plan.items[1].disposition == "docs"
    assert plan.items[2].disposition == "changelog"
    skipped = [i for i in plan.items if i.disposition == "skip"]
    assert not skipped  # nits omitted entirely from actionable list
    assert plan.skipped_nits == 1


def test_inbox_roundtrip(tmp_path: Path) -> None:
    path = write_inbox(_findings(), root=tmp_path)
    assert path.exists()
    loaded = load_inbox(pr=42, root=tmp_path)
    assert [f.finding_id for f in loaded] == [f.finding_id for f in _findings()]
    assert loaded[0].path == "src/quant/foo/bar.py"


def test_write_inbox_requires_findings_or_explicit_pr(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="findings or an explicit pr"):
        write_inbox([], root=tmp_path)


def test_plan_actions_rejects_non_positive_max_items() -> None:
    with pytest.raises(ValueError, match="max_items must be >= 1"):
        plan_actions(_findings(), max_items=0)
