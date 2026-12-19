"""docsgov module discipline -- high cohesion, zero coupling, machine-enforced (not declared in
comments).

User requirement (2026-07-11): the docs-governance CI is consolidated into one module that can be
developed/tested independently. These two tests turn "independent" into a constraint that can go
red:
1. docsgov never imports any other quant.* submodule (it can be lifted out whole);
2. the module top level imports only the stdlib (sole exemption: a lazy pandas inside a function
   body, for the ledger collector) -- so the lightweight CI job can run
   `PYTHONPATH=src python3 -m quant.docsgov` with zero uv sync.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

DOCSGOV = Path(__file__).resolve().parents[2] / "src/quant/docsgov"


def _top_level_imports(py: Path) -> list[str]:
    mods = []
    for node in ast.parse(py.read_text()).body:
        if isinstance(node, ast.Import):
            mods.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.append(node.module)
    return mods


def test_no_coupling_to_the_rest_of_quant() -> None:
    for py in DOCSGOV.glob("*.py"):
        for mod in _top_level_imports(py):
            if mod.startswith("quant"):
                assert mod.startswith("quant.docsgov"), (
                    f"{py.name} imports {mod} — docsgov must stay decoupled from quant.*"
                )


def test_top_level_imports_are_stdlib_only() -> None:
    for py in DOCSGOV.glob("*.py"):
        for mod in _top_level_imports(py):
            root = mod.split(".")[0]
            if root == "quant":
                continue  # internal, covered by the coupling test
            assert root in sys.stdlib_module_names, (
                f"{py.name} imports third-party {mod!r} at module top level — "
                "docsgov must be runnable without uv sync (lazy-import inside functions)"
            )
