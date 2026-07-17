"""CLI:``python -m quant.review <cmd>``.

Commands:

- ``sync --pr N``: fetch GitHub PR activity → inbox + action plan
  (exit 0 on successful sync; ``--strict`` → 1 if open findings remain)
- ``inbox --pr N``: print persisted inbox
- ``plan --pr N``: recompute plan from inbox (``--strict`` same as sync)
- ``rubric --changed-file F`` (repeatable): local structural rubric
- ``merge-gate --pr N``: **repo CI only** — ignores Cursor Bugbot entirely

``--json`` for machine-readable output (agent-facing).

Merge policy: Bugbot is advisory. Agents squash-merge when GitHub Actions are
green; never wait on Bugbot usage/spend limits.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from quant.review.gh import fetch_pr_activity
from quant.review.inbox import load_inbox
from quant.review.merge import blocking_ci_failures, merge_allowed
from quant.review.plan import plan_actions
from quant.review.rubric import check_rubric
from quant.review.sync import sync_pr


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="quant.review", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_sync = sub.add_parser("sync", help="fetch PR review activity into inbox")
    p_sync.add_argument("--pr", type=int, required=True)
    p_sync.add_argument("--repo", default=None, help="owner/name (default: gh remote)")
    p_sync.add_argument("--inbox-root", type=Path, default=None)
    p_sync.add_argument("--json", dest="use_json", action="store_true")
    p_sync.add_argument(
        "--strict",
        action="store_true",
        help="exit 1 when open findings remain (default: always 0 on sync success)",
    )

    p_inbox = sub.add_parser("inbox", help="read persisted inbox")
    p_inbox.add_argument("--pr", type=int, required=True)
    p_inbox.add_argument("--inbox-root", type=Path, default=None)
    p_inbox.add_argument("--json", dest="use_json", action="store_true")

    p_plan = sub.add_parser("plan", help="action plan from inbox")
    p_plan.add_argument("--pr", type=int, required=True)
    p_plan.add_argument("--inbox-root", type=Path, default=None)
    p_plan.add_argument("--json", dest="use_json", action="store_true")
    p_plan.add_argument(
        "--strict",
        action="store_true",
        help="exit 1 when open findings remain (default: always 0)",
    )

    p_rubric = sub.add_parser("rubric", help="local structural rubric on changed files")
    p_rubric.add_argument(
        "--changed-file",
        action="append",
        default=[],
        dest="changed",
        help="path relative to repo root (repeatable)",
    )
    p_rubric.add_argument("--root", type=Path, default=Path("."))
    p_rubric.add_argument("--pr", type=int, default=0)
    p_rubric.add_argument("--json", dest="use_json", action="store_true")

    p_merge = sub.add_parser(
        "merge-gate",
        help="repo-CI merge gate (ignores Cursor Bugbot check)",
    )
    p_merge.add_argument("--pr", type=int, required=True)
    p_merge.add_argument("--repo", default=None)
    p_merge.add_argument("--json", dest="use_json", action="store_true")

    args = ap.parse_args(argv)

    if args.cmd == "sync":
        findings, plan = sync_pr(args.pr, repo=args.repo, inbox_root=args.inbox_root)
        if args.use_json:
            print(
                json.dumps(
                    {
                        "pr": args.pr,
                        "findings": [f.to_dict() for f in findings],
                        "plan": plan.to_dict(),
                        "merge_policy": "repo_ci_only",
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
        else:
            print(f"synced PR #{args.pr}: {len(findings)} findings, {plan.open_count} open")
            if plan.note:
                print(f"NOTE  {plan.note}")
            for item in plan.items:
                print(
                    f"  [{item.severity}] {item.disposition}: {item.summary}"
                    + (f" @ {item.path}:{item.line}" if item.path else "")
                )
            print("NOTE  merge gate = repo CI only; Bugbot is advisory (never blocks merge)")
        if args.strict and plan.open_count > 0:
            return 1
        return 0

    if args.cmd == "inbox":
        findings = load_inbox(args.pr, root=args.inbox_root)
        if args.use_json:
            print(json.dumps([f.to_dict() for f in findings], ensure_ascii=False, indent=2))
        else:
            for f in findings:
                print(f"[{f.severity}/{f.category}] {f.title} ({f.finding_id})")
        return 0

    if args.cmd == "plan":
        findings = load_inbox(args.pr, root=args.inbox_root)
        plan = plan_actions(findings)
        if args.use_json:
            print(json.dumps(plan.to_dict(), ensure_ascii=False, indent=2))
        else:
            print(f"PR #{plan.pr}: {plan.open_count} open, {plan.skipped_nits} nits skipped")
            if plan.note:
                print(f"NOTE  {plan.note}")
            for item in plan.items:
                print(f"  [{item.severity}] {item.disposition}: {item.summary}")
        if args.strict and plan.open_count > 0:
            return 1
        return 0

    if args.cmd == "rubric":
        findings = check_rubric(root=args.root, changed=list(args.changed), pr=args.pr)
        if args.use_json:
            print(json.dumps([f.to_dict() for f in findings], ensure_ascii=False, indent=2))
        else:
            for f in findings:
                print(f"FAIL  [{f.category}] {f.title}: {f.body}")
            if not findings:
                print("OK  rubric clean")
        return 0 if not findings else 1

    if args.cmd == "merge-gate":
        payload: dict[str, Any] = fetch_pr_activity(args.pr, repo=args.repo)
        checks = list(payload.get("checks") or [])
        allowed = merge_allowed(checks)
        failures = blocking_ci_failures(checks)
        out = {
            "pr": args.pr,
            "merge_allowed": allowed,
            "merge_policy": "repo_ci_only",
            "blocking_failures": failures,
            "note": ("Cursor Bugbot is ignored. Green GitHub Actions ⇒ agents may squash-merge."),
        }
        if args.use_json:
            print(json.dumps(out, ensure_ascii=False, indent=2))
        elif allowed:
            print(f"OK  PR #{args.pr} merge_allowed (repo CI green; Bugbot ignored)")
        else:
            print(f"BLOCK PR #{args.pr}: repo CI failures:")
            for fail in failures:
                print(f"  - {fail['name']}: {fail['conclusion']}")
        return 0 if allowed else 1

    return 2


if __name__ == "__main__":
    sys.exit(main())
