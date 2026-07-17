"""docsgov 模块纪律 — 高内聚、零耦合,机器强制(而非注释声明).

用户要求(2026-07-11):文档治理 CI 集合成一个可独立开发/测试的模块。这两条测试把
"独立"变成可红的约束:
1. docsgov 绝不 import quant.* 的任何其他子模块(可整体摘走);
2. 模块顶层只 import stdlib(唯一豁免:函数体内的惰性 pandas,给 ledger 收集器)——
   所以 CI 的轻量 job 可以 `PYTHONPATH=src python3 -m quant.docsgov`,零 uv sync。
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
