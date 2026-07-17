"""quant.review 模块纪律 — 高内聚、零耦合(与 docsgov 同型)."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

REVIEW = Path(__file__).resolve().parents[2] / "src/quant/review"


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
                assert mod.startswith("quant.review"), (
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
