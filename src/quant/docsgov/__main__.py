"""CLI:``python -m quant.docsgov <check>``.

- ``refs`` / ``freshness`` / ``inventory`` / ``impact`` / ``changelog`` / ``preamble``: stdlib-only;
- ``changelog``: 改 src/quant 代码必须同 PR 新增 ``changelog.d/*.md`` 碎片(带 PR link +
  bullet)硬闸(qs-t2s2:碎片目录,发布时 ``scripts/changelog_compile.py`` 聚合进
  ``docs/changelog.md``,避免单文件顶部插入的并行冲突);
- ``preamble``: changelog 标题+维护约定前言必须在(防 cherry-pick 吞头)+ docs/** 不得含冲突标记
  + 当前分支提交消息不得含 skip-ci 指令(防 squash body 泄漏静默压 CI)(qs-4dk / qs-cdk7 项 1);
- ``ideas``: 需要 pandas 读 ledger;
- ``module-map``: `docs/architecture/module-map.md` 的 AUTOGEN 表体是否与 AST 现状一致(qs-6yyk.27);
  ``--write`` 重新生成并写回提交的页面,不带 ``--write`` 时只检查、漂了就 FAIL;
- ``all``: 七个硬闸 + impact + changelog + preamble;freshness-warn 只打印不置红;
- ``narrative --base <ref>``: advisory 报告;
- ``touch <docs/页.md>``: review 过某现状页后刷新 last_reviewed;
- ``touch --all-reviewed``: 批量刷新所有已注册页;
- ``auto-touch --base <ref>``: PR 合并后自动 touch 改动过的页面.

退出码:硬 finding 存在 → 1;否则 0.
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
        # 独立 `changelog` 与 `all` 都用真 diff(dev 本地也能自查);拿不到 diff → 优雅退空
        cl_changed, _ = changed_files(args.base)
        # DOCSGOV_PR_NUMBER: CI 在 pull_request 事件里传 github.event.pull_request.number
        # (见 .github/workflows/ci.yml)——给了就把 PR-link 判据收紧成"必须是本 PR 自己的
        # 号",不能靠引用别的票混过闸。本地/push 事件没有这个变量时 `or None` 退回宽松判据。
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
