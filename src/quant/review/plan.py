"""Findings → prioritized ActionPlan for the implementer agent."""

from __future__ import annotations

from quant.review.models import ActionItem, ActionPlan, Disposition, ReviewFinding

_SEV_ORDER = {"blocker": 0, "major": 1, "minor": 2, "nit": 3}
_DEFAULT_MAX_ITEMS = 25


def _disposition(finding: ReviewFinding) -> Disposition:
    if finding.severity == "nit":
        return "skip"
    if finding.category == "docs":
        return "docs"
    if finding.category == "changelog":
        return "changelog"
    if finding.category in {"correctness", "security", "coupling", "design", "test"}:
        return "fix"
    return "fix"


def plan_actions(
    findings: list[ReviewFinding],
    *,
    max_items: int = _DEFAULT_MAX_ITEMS,
) -> ActionPlan:
    """Order by severity; omit nits; cap actionable items (overflow noted)."""
    if max_items < 1:
        raise ValueError("max_items must be >= 1")
    if not findings:
        return ActionPlan(pr=0, items=(), open_count=0, skipped_nits=0, overflow_count=0, note=None)
    pr = findings[0].pr
    skipped = sum(1 for f in findings if f.severity == "nit")
    actionable = [f for f in findings if f.severity != "nit"]
    actionable.sort(key=lambda f: (_SEV_ORDER[f.severity], f.category, f.finding_id))
    overflow = max(0, len(actionable) - max_items)
    kept = actionable[:max_items]
    items = tuple(
        ActionItem(
            finding_id=f.finding_id,
            disposition=_disposition(f),
            summary=f.title,
            path=f.path,
            line=f.line,
            severity=f.severity,
            category=f.category,
        )
        for f in kept
    )
    note = None
    if overflow:
        note = (
            f"{overflow} lower-severity finding(s) deferred — re-sync after clearing "
            f"the top {len(items)} (prop-shop review budgets stay finite)."
        )
    return ActionPlan(
        pr=pr,
        items=items,
        open_count=len(items),
        skipped_nits=skipped,
        overflow_count=overflow,
        note=note,
    )
