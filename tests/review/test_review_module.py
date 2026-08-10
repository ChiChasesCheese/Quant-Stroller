"""quant.review 模块纪律 — 高内聚、零耦合(与 docsgov 同型).

stdlib-only 这条纪律要保的是一件具体的事:``python -m quant.review sync --pr N``
在**没有 uv sync 的机器上**也能跑(Cursor Cloud / fornax / 别人的 Claude Code)。
argparse 那条前门因此必须全程只碰 stdlib。

``commands.py`` 是 qs-e1nu.11 之后的**第二条前门**:click 版本,由 ``quant.cli``
的加载器按需 import。它按定义不在裸 python 路径上——能走到它,click 已经装好了。
所以它豁免 stdlib-only,而豁免的安全性不靠承诺:
``test_the_click_adapter_is_off_the_bare_python_path`` 断言包内**没有任何**别的模块
import 它,一旦有人把它接进 argparse 那条路,豁免立刻失效、这条闸立刻红。
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

REVIEW = Path(__file__).resolve().parents[2] / "src/quant/review"

# click 前门:见模块 docstring。只有这一个文件豁免 stdlib-only。
CLICK_ADAPTER = "commands.py"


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
        if py.name == CLICK_ADAPTER:
            continue
        for mod in _top_level_imports(py):
            root = mod.split(".")[0]
            if root == "quant":
                continue
            assert root in sys.stdlib_module_names, (
                f"{py.name} imports third-party {mod!r} at module top level — "
                "quant.review must be runnable without uv sync"
            )


def test_the_click_adapter_is_off_the_bare_python_path() -> None:
    """The exemption above is only safe while nothing in the package reaches the adapter.

    Asserted over the whole file text, not just top-level imports: a function-local
    ``from quant.review.commands import ...`` would put click on the bare-python path just
    as effectively, and would be exactly the kind of edit that looks harmless.
    """
    adapter = REVIEW / CLICK_ADAPTER
    assert adapter.is_file(), f"{CLICK_ADAPTER} missing — drop the exemption too"
    for py in REVIEW.glob("*.py"):
        if py.name == CLICK_ADAPTER:
            continue
        text = py.read_text(encoding="utf-8")
        assert "quant.review.commands" not in text, (
            f"{py.name} reaches the click adapter — quant.review would stop being runnable "
            "without uv sync, and the stdlib-only exemption for it is no longer safe"
        )


def test_the_click_adapter_really_is_the_thing_being_exempted_positive_control() -> None:
    """If commands.py ever became stdlib-only, the exemption would be dead weight."""
    third_party = [
        m
        for m in _top_level_imports(REVIEW / CLICK_ADAPTER)
        if m.split(".")[0] not in sys.stdlib_module_names and not m.startswith("quant")
    ]
    assert third_party == ["click"], third_party
