"""CLI:``python -m quant.docsgov <check>``.

- ``refs`` / ``freshness`` / ``inventory`` / ``impact`` / ``changelog`` / ``preamble``: stdlib-only;
- ``changelog``: changing src/quant code must add a ``changelog.d/*.md`` fragment in the same PR
  (with a PR link + bullet) — hard gate (qs-t2s2: a fragment directory; at release time
  ``scripts/changelog_compile.py`` aggregates it into ``docs/changelog.md``, avoiding the
  parallel conflicts of inserting at the top of a single file);
- ``preamble``: the changelog title + maintenance-convention preamble must be present (guards
  against a cherry-pick swallowing the head) + docs/** must not contain conflict markers
  + the current branch's commit messages must not contain a skip-ci directive (guards against a
  squash body leaking one and silently suppressing CI) (qs-4dk / qs-cdk7 item 1);
- ``ideas``: needs pandas to read the ledger;
- ``module-map``: whether the AUTOGEN table body of `docs/architecture/module-map.md` matches the
  current AST (qs-6yyk.27); ``--write`` regenerates it and writes back the committed page;
  without ``--write`` it only checks and FAILs on drift;
- ``all``: the seven hard gates + impact + changelog + preamble; freshness-warn only prints and
  does not turn red;
- ``narrative --base <ref>``: advisory report;
- ``touch <docs/page.md>``: refresh last_reviewed after reviewing a shipped-state page;
- ``touch --all-reviewed``: bulk-refresh all registered pages;
- ``auto-touch --base <ref>``: after a PR merges, automatically touch the pages it changed.

Exit code: 1 if a hard finding exists; otherwise 0.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from quant.docsgov.changelog import added_fragment_lines, check_changelog
from quant.docsgov.freshness import (
    auto_touch_on_merge,
    check_freshness,
    touch_all_reviewed,
    touch_page,
)
from quant.docsgov.ideas import check_ideas, collect_families
from quant.docsgov.impact import check_impact
from quant.docsgov.inventory import check_inventory
from quant.docsgov.module_map import check_module_map, write_module_map
from quant.docsgov.narrative import changed_files, render
from quant.docsgov.preamble import (
    CHANGELOG_PATH,
    check_changelog_preamble,
    check_no_conflict_markers,
    check_no_skip_ci_directives,
    commit_messages,
)
from quant.docsgov.refs import Finding, check_repo_refs

ROOT = Path(__file__).resolve().parents[3]
CONFIG = ROOT / "config/docsgov.json"
IMPACT_CONFIG = ROOT / "config/docsgov-impact.json"


def _config() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(CONFIG.read_text())
    return data


def _report(
    findings: list[Finding], *, use_json: bool = False
) -> tuple[list[Finding], list[Finding]]:
    hard = [f for f in findings if f.kind != "freshness-warn"]
    soft = [f for f in findings if f.kind == "freshness-warn"]

    if use_json:
        out = {
            "hard": [
                {"doc": f.doc, "kind": f.kind, "target": f.target, "detail": f.detail} for f in hard
            ],
            "soft": [
                {"doc": f.doc, "kind": f.kind, "target": f.target, "detail": f.detail} for f in soft
            ],
            "summary": {
                "hard_count": len(hard),
                "soft_count": len(soft),
                "total": len(findings),
            },
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        for f in soft:
            print(f"WARN  [{f.kind}] {f.doc}: {f.detail}")
        for f in hard:
            print(f"FAIL  [{f.kind}] {f.doc} -> {f.target}: {f.detail}")

    return hard, soft


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="quant.docsgov", description=__doc__)
    ap.add_argument(
        "check",
        choices=[
            "refs",
            "ideas",
            "freshness",
            "inventory",
            "impact",
            "changelog",
            "preamble",
            "narrative",
            "module-map",
            "all",
            "touch",
            "auto-touch",
        ],
    )
    ap.add_argument("page", nargs="?", help="touch: the registered page to stamp")
    ap.add_argument("--base", default="origin/main", help="narrative/auto-touch: diff base ref")
    ap.add_argument("--all-reviewed", action="store_true", help="touch: stamp all registered pages")
    ap.add_argument("--json", dest="use_json", action="store_true", help="machine-readable output")
    ap.add_argument(
        "--write",
        action="store_true",
        help="module-map: regenerate docs/architecture/module-map.md in place instead of checking it",
    )
    args = ap.parse_args(argv)

    if args.check == "module-map" and args.write:
        path = write_module_map(ROOT)
        print(f"wrote {path.relative_to(ROOT)}")
        return 0

    if args.check == "narrative":
        print(render(args.base))
        return 0

    if args.check == "touch":
        if args.all_reviewed:
            count = touch_all_reviewed(CONFIG, root=ROOT)
            print(f"touched {count} pages -> today")
            return 0
        if not args.page:
            ap.error("touch requires a page path or --all-reviewed")
        touch_page(CONFIG, args.page)
        print(f"touched {args.page} -> today")
        return 0

    if args.check == "auto-touch":
        changed, _ = changed_files(args.base)
        touched = auto_touch_on_merge(CONFIG, changed)
        if touched:
            print(f"auto-touched {len(touched)} pages:")
            for p in touched:
                print(f"  {p}")
        else:
            print("no freshness pages changed in this diff")
        return 0

    cfg = _config()
    findings: list[Finding] = []

    if args.check in ("refs", "all"):
        findings += check_repo_refs(ROOT, cfg)
    if args.check in ("ideas", "all"):
        # The git mirror, not the retired in-repo dir: since ADR-0009 the canonical ledger
        # lives outside the worktree, and CI/docs builds only ever have the mirror.
        findings += check_ideas(
            ROOT, cfg, families=collect_families(ROOT / "research/ledger_snapshot.parquet")
        )
    if args.check in ("inventory", "all"):
        findings += check_inventory(ROOT, cfg)
    if args.check in ("module-map", "all"):
        findings += check_module_map(ROOT)
    if args.check in ("freshness", "all"):
        findings += check_freshness(ROOT, cfg)
    if args.check in ("impact", "all"):
        changed, _ = changed_files(args.base) if args.check == "all" else ([], [])
        pr_files = changed  # in `all` mode, check against same diff
        findings += check_impact(ROOT, changed, pr_files=pr_files)
    if args.check in ("changelog", "all"):
        # Both the standalone `changelog` and `all` use the real diff (a local dev can self-check
        # too); if no diff is available, degrade gracefully to empty.
        cl_changed, _ = changed_files(args.base)
        # DOCSGOV_PR_NUMBER: CI passes github.event.pull_request.number on pull_request events
        # (see .github/workflows/ci.yml) — when given, the PR-link criterion tightens to "must be
        # this PR's own number", so referencing another ticket cannot sneak past the gate. Local /
        # push events have no such variable, and `or None` falls back to the lenient criterion.
        findings += check_changelog(
            cl_changed,
            fragment_added_lines=added_fragment_lines(args.base),
            expected_pr=os.environ.get("DOCSGOV_PR_NUMBER") or None,
        )
    if args.check in ("preamble", "all"):
        # State checks (not diff checks): read the file as it stands on disk so a
        # cherry-pick that *removed* the header — which wouldn't show as an "added"
        # changelog line — still gets caught.
        changelog_file = ROOT / CHANGELOG_PATH
        if changelog_file.is_file():
            findings += check_changelog_preamble(changelog_file.read_text(encoding="utf-8"))
        findings += check_no_conflict_markers(ROOT)
        # Diff check (not state): only the *current branch's* new commits matter — a
        # skip-ci directive already merged into main's history isn't this PR's problem.
        findings += check_no_skip_ci_directives(commit_messages(args.base, cwd=ROOT))

    hard, soft = _report(findings, use_json=args.use_json)
    if not findings and not args.use_json:
        print(f"docsgov {args.check}: clean")
    elif not hard and not args.use_json:
        print(f"docsgov {args.check}: {len(soft)} warning(s), no hard failures")
    return 1 if hard else 0


if __name__ == "__main__":
    sys.exit(main())
