"""Every ``quant.*`` import in ``research/**/*.py`` must resolve against ``src/quant`` — statically.

Research scripts are the reproducibility arm of the ledger: a verdict whose script no longer
imports is a verdict nobody can rerun. Scripts are not imported by the test suite, so a
renamed module or a dropped symbol in ``src/quant`` breaks them silently — until someone
follows the ledger back to the script and hits ``ImportError``. This gate closes that hole
without executing anything: it parses each research script with ``ast``, and for each
``import quant.X`` / ``from quant.X import Y`` checks that the module file exists under
``src/quant`` and (for ``from`` imports) that ``Y`` is a submodule or a top-level name of the
target module's source. Purely static, so heavy optional dependencies (torch for ``quant.sit``,
nautilus, ccxt) are never touched and the check runs anywhere.

Scope: ``research/**`` including ``archive/`` and ``probes/`` (qs-6yyk.11) — archived scripts
keep their reproducibility promise too. Names re-exported through ``from .sub import *`` are
followed one level; a module that defines ``__getattr__`` accepts any name (lazy re-export).
"""

from __future__ import annotations

import ast
from functools import cache
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SRC_QUANT = REPO / "src" / "quant"
RESEARCH = REPO / "research"

_SKIP_DIRS = {"__pycache__", "data_cache", "logs", "ops"}


def _research_scripts() -> list[Path]:
    return sorted(
        p
        for p in RESEARCH.rglob("*.py")
        if not (set(p.relative_to(RESEARCH).parts[:-1]) & _SKIP_DIRS)
    )


def _module_path(dotted: str) -> Path | None:
    """``quant.a.b`` -> ``src/quant/a/b.py`` or ``src/quant/a/b/__init__.py``, else None."""
    parts = dotted.split(".")
    if parts[0] != "quant":
        return None
    rel = SRC_QUANT.joinpath(*parts[1:]) if len(parts) > 1 else SRC_QUANT
    if (rel / "__init__.py").is_file():
        return rel / "__init__.py"
    if rel.with_suffix(".py").is_file():
        return rel.with_suffix(".py")
    return None


@cache
def _exports(dotted: str, _depth: int = 0) -> frozenset[str] | None:
    """Top-level names bound in the module's source (defs, classes, assignments, imports),
    plus its subpackages/submodules. ``None`` = module missing. A module-level ``__getattr__``
    or a star import deeper than we follow yields ``{"*"}`` (accept anything)."""
    path = _module_path(dotted)
    if path is None:
        return None
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    for node in tree.body:
        stmts = [node]
        # names bound inside try/except/if at module level (optional deps, TYPE_CHECKING) count
        if isinstance(node, ast.Try | ast.If):
            stmts = list(ast.walk(node))
        for st in stmts:
            if isinstance(st, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                names.add(st.name)
            elif isinstance(st, ast.Assign):
                for t in st.targets:
                    names.update(_targets(t))
            elif isinstance(st, ast.AnnAssign | ast.AugAssign) and isinstance(st.target, ast.Name):
                names.add(st.target.id)
            elif isinstance(st, ast.Import):
                names.update((a.asname or a.name).split(".")[0] for a in st.names)
            elif isinstance(st, ast.ImportFrom):
                for a in st.names:
                    if a.name == "*":
                        target = _resolve_relative(dotted, path, st)
                        star = _exports(target, _depth + 1) if _depth < 2 and target else None
                        names.update(star or {"*"})
                    else:
                        names.add(a.asname or a.name)
    if "__getattr__" in names:
        names.add("*")
    if path.name == "__init__.py":
        for child in path.parent.iterdir():
            if child.suffix == ".py" and child.name != "__init__.py":
                names.add(child.stem)
            elif child.is_dir() and (child / "__init__.py").is_file():
                names.add(child.name)
    return frozenset(names)


def _targets(t: ast.expr) -> set[str]:
    if isinstance(t, ast.Name):
        return {t.id}
    if isinstance(t, ast.Tuple | ast.List):
        return {n for e in t.elts for n in _targets(e)}
    return set()


def _resolve_relative(dotted: str, path: Path, node: ast.ImportFrom) -> str | None:
    if node.level == 0:
        return node.module
    base = dotted if path.name == "__init__.py" else dotted.rsplit(".", 1)[0]
    parts = base.split(".")
    if node.level > 1:
        parts = parts[: -(node.level - 1)] or parts
    return ".".join([*parts, node.module] if node.module else parts)


def _unresolved(script: Path) -> list[str]:
    tree = ast.parse(script.read_text(encoding="utf-8"), filename=str(script))
    bad: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name.split(".")[0] == "quant" and _module_path(a.name) is None:
                    bad.append(f"L{node.lineno}: import {a.name} — no such module")
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            if node.module.split(".")[0] != "quant":
                continue
            exported = _exports(node.module)
            if exported is None:
                bad.append(f"L{node.lineno}: from {node.module} — no such module")
                continue
            if "*" in exported:
                continue
            for a in node.names:
                if a.name != "*" and a.name not in exported:
                    bad.append(f"L{node.lineno}: from {node.module} import {a.name} — no such name")
    return bad


_SCRIPTS = _research_scripts()


def test_discovery_is_not_empty_positive_control() -> None:
    """Guards the guard: an empty walk would make every case below vacuously pass."""
    assert len(_SCRIPTS) > 200, len(_SCRIPTS)
    rel = {str(p.relative_to(RESEARCH)) for p in _SCRIPTS}
    assert "gen_golden_decisions.py" in rel
    assert any(r.startswith("archive/") for r in rel), "archive/ must be scanned too"
    assert any(r.startswith("probes/") for r in rel), "probes/ must be scanned too"


def test_detector_flags_a_missing_name_positive_control(tmp_path: Path) -> None:
    """The check must actually fire on a known-bad import (module and name)."""
    bad = tmp_path / "bad.py"
    bad.write_text(
        "from quant.experiment.ledger import LedgerRoot, no_such_symbol_xyz\n"
        "import quant.no_such_module_xyz\n"
        "from quant.no_such_pkg import anything\n",
        encoding="utf-8",
    )
    problems = _unresolved(bad)
    assert len(problems) == 3, problems
    assert any("no_such_symbol_xyz" in p for p in problems)
    assert any("quant.no_such_module_xyz" in p for p in problems)
    assert any("quant.no_such_pkg" in p for p in problems)


@pytest.mark.parametrize("script", _SCRIPTS, ids=lambda p: str(p.relative_to(RESEARCH)))
def test_every_quant_import_resolves(script: Path) -> None:
    problems = _unresolved(script)
    assert not problems, f"{script.relative_to(REPO)}:\n  " + "\n  ".join(problems)
