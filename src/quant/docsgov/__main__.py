"""CLI:``python -m quant.docsgov <check>``.

- ``refs`` / ``freshness``:stdlib-only,轻量 CI job 可 ``PYTHONPATH=src python3`` 直跑;
- ``ideas``:需要 pandas 读 ledger(CI 在 uv 环境的 quality job 里跑);
- ``all``:三个硬闸(refs + ideas + freshness);freshness-warn 只打印不置红;
- ``narrative --base <ref>``:advisory 报告(FLAG 首行,scripts/check_docs_sync.py shim 用);
- ``touch <docs/页.md>``:review 过某现状页后刷新 last_reviewed。

退出码:硬 finding 存在 → 1;否则 0。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from quant.docsgov.freshness import check_freshness, touch_page
from quant.docsgov.ideas import check_ideas, collect_families
from quant.docsgov.narrative import render
from quant.docsgov.refs import Finding, check_repo_refs

ROOT = Path(__file__).resolve().parents[3]
CONFIG = ROOT / "config/docsgov.json"


def _config() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(CONFIG.read_text())
    return data


def _report(findings: list[Finding]) -> tuple[list[Finding], list[Finding]]:
    hard = [f for f in findings if f.kind != "freshness-warn"]
    soft = [f for f in findings if f.kind == "freshness-warn"]
    for f in soft:
        print(f"WARN  [{f.kind}] {f.doc}: {f.detail}")
    for f in hard:
        print(f"FAIL  [{f.kind}] {f.doc} -> {f.target}: {f.detail}")
    return hard, soft


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="quant.docsgov", description=__doc__)
    ap.add_argument("check", choices=["refs", "ideas", "freshness", "narrative", "all", "touch"])
    ap.add_argument("page", nargs="?", help="touch: the registered page to stamp")
    ap.add_argument("--base", default="origin/main", help="narrative: diff base ref")
    args = ap.parse_args(argv)

    if args.check == "narrative":
        print(render(args.base))
        return 0
    if args.check == "touch":
        if not args.page:
            ap.error("touch requires a page path")
        touch_page(CONFIG, args.page)
        print(f"touched {args.page} -> today")
        return 0

    cfg = _config()
    findings: list[Finding] = []
    if args.check in ("refs", "all"):
        findings += check_repo_refs(ROOT, cfg)
    if args.check in ("ideas", "all"):
        findings += check_ideas(ROOT, cfg, families=collect_families(ROOT / "research/ledger"))
    if args.check in ("freshness", "all"):
        findings += check_freshness(ROOT, cfg)
    hard, soft = _report(findings)
    if not findings:
        print(f"docsgov {args.check}: clean")
    elif not hard:
        print(f"docsgov {args.check}: {len(soft)} warning(s), no hard failures")
    return 1 if hard else 0


if __name__ == "__main__":
    sys.exit(main())
