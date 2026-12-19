"""impact — the code-change -> doc-change impact gate.

``config/docsgov-impact.json`` defines code glob -> docs mapping rules. When a PR changes a code
file matching a pattern but the affected docs page is not in the same PR's diff -> WARN or FAIL.

Mechanism: pure text matching, no quant.* module is imported. It reads the changed-files list of
the git diff (supplied by narrative.changed_files), matches the impact rules, and emits
structured findings.
"""

from __future__ import annotations

import fnmatch
from pathlib import Path
from typing import Any

from quant.docsgov.refs import Finding


def load_impact_rules(config_file: Path) -> list[dict[str, Any]]:
    """Load impact rules from config/docsgov-impact.json."""
    if not config_file.is_file():
        return []
    import json

    data = json.loads(config_file.read_text())
    rules: list[dict[str, Any]] = data.get("rules", [])
    return rules


def check_impact(
    root: Path,
    changed_files: list[str],
    *,
    rules: list[dict[str, Any]] | None = None,
    pr_files: list[str] | None = None,
) -> list[Finding]:
    """Check if code changes require doc updates that are missing from the PR.

    Args:
        root: Repo root.
        changed_files: Files changed in this PR (from git diff).
        rules: Impact rules (loaded from config).
        pr_files: All files in the PR (for checking if docs were updated).
    """
    if rules is None:
        rules = load_impact_rules(root / "config/docsgov-impact.json")
    if not rules:
        return []
    if pr_files is None:
        pr_files = changed_files

    findings: list[Finding] = []
    for rule in rules:
        pattern = rule.get("pattern", "")
        required_docs = rule.get("docs", [])
        severity = rule.get("severity", "warn")

        # Check if any changed file matches the pattern
        matched_code = [f for f in changed_files if fnmatch.fnmatch(f, pattern)]
        if not matched_code:
            continue

        # Check if required docs are in the PR
        for doc_path in required_docs:
            if doc_path not in pr_files:
                findings.append(
                    Finding(
                        doc_path,
                        f"impact-{severity}",
                        doc_path,
                        f"{', '.join(matched_code)} changed → {doc_path} not in this PR. "
                        f"Review if doc update needed.",
                    )
                )
    return findings
