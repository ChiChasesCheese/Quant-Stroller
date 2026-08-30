"""quant.review 模块纪律 — 高内聚、零耦合(与 docsgov 同型).

stdlib-only 这条纪律要保的是一件具体的事:``python -m quant.review sync --pr N``
在**没有 uv sync 的机器上**也能跑(Cursor Cloud / fornax / 别人的 Claude Code)。
argparse 那条前门因此必须全程只碰 stdlib。

qs-6yyk.4 之前还有一条 click 版前门(``commands.py``,``quant review-sync`` 等)豁免
stdlib-only,审计发现它只是把 argv 拼装后转发给 argparse 前门,双前门没有独立存在的理由
——已删,``python -m quant.review <sub>`` 是唯一入口,豁免连带删除。
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

REVIEW = Path(__file__).resolve().parents[2] / "src/quant/review"

# qs-6yyk.4: review/bd_cli.py was a byte-for-byte near-duplicate of core/bd_cli.py
# (only diff: a loguru warning line, since dropped — core/bd_cli.py is stdlib-only
# too). One shared seam beats a forked copy; allowlisted explicitly rather than
# widening the whole-package rule.
_ALLOWED_QUANT_IMPORTS = frozenset({"quant.core.bd_cli"})


def _top_level_imports(py: Path) -> list[str]:
    mods = []
    for node in ast.parse(py.read_text()).body:
        if isinstance(node, ast.Import):
            mods.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.append(node.module)
    return mods


def test_no_coupling_to_the_rest_of_quant() -> None:
    assert REVIEW.is_dir(), "quant.review package must exist"
    for py in REVIEW.glob("*.py"):
        for mod in _top_level_imports(py):
            if mod.startswith("quant"):
                assert mod.startswith("quant.review") or mod in _ALLOWED_QUANT_IMPORTS, (
                    f"{py.name} imports {mod} — review must stay decoupled from quant.*"
                )


def test_top_level_imports_are_stdlib_only() -> None:
    for py in REVIEW.glob("*.py"):
        for mod in _top_level_imports(py):
            root = mod.split(".")[0]
            if root == "quant":
                continue
            assert root in sys.stdlib_module_names, (
                f"{py.name} imports third-party {mod!r} at module top level — "
                "quant.review must be runnable without uv sync"
            )
