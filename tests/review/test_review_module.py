"""quant.review module discipline -- high cohesion, zero coupling (same type as docsgov).

What the stdlib-only discipline protects is one concrete thing: ``python -m quant.review sync
--pr N`` can run on **a machine without uv sync** (Cursor Cloud / fornax / someone else's Claude
Code). The argparse front door must therefore touch only the stdlib, all the way through.

Before qs-6yyk.4 there was also a click front door (``commands.py``, ``quant review-sync`` etc.)
exempt from stdlib-only; the audit found it merely assembled argv and forwarded to the argparse
front door, so two front doors had no reason to exist independently -- deleted,
``python -m quant.review <sub>`` is the only entry, and the exemption went with it.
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
