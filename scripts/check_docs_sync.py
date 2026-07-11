"""Thin shim — 逻辑已迁入 `quant.docsgov.narrative`(文档治理统一模块).

保留此入口是为了 CI 契约不变(`python3 scripts/check_docs_sync.py --base ...`,
stdout 首行 FLAG=true/false)和既有测试的导入路径。stdlib-only,无需 uv sync。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# path bootstrap must run before this import
from quant.docsgov.narrative import (
    classify_changelog,
    classify_research_log,
    render,
)

__all__ = ["classify_changelog", "classify_research_log"]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", default="origin/main", help="对比基准 ref")
    print(render(ap.parse_args().base))


if __name__ == "__main__":
    main()
