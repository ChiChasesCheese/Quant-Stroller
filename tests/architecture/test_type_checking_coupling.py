"""Forbidden edges stay forbidden inside ``if TYPE_CHECKING:`` too (qs-e1nu.20).

``.importlinter`` sets ``exclude_type_checking_imports = True``, which is correct for
its purpose — a type-only import is not a runtime dependency, and the runtime graph is
what the tiers contract is about. But it opens a specific, quiet hole in the *review*
story: a refactor can "fix" a forbidden edge by moving the import under
``if TYPE_CHECKING:`` and ``lint-imports`` goes green while the design coupling is
completely untouched. The signature still names the foreign type; the packages still
cannot be understood or shipped apart; only the evidence disappeared.

This was verified, not assumed: injecting
``if TYPE_CHECKING: from quant.experiment.gates import GateResult`` into
``quant/data/baseline.py`` leaves ``lint-imports`` reporting *9 kept, 0 broken* while
``test_no_forbidden_edge_hides_in_a_type_checking_block`` below goes red.

So this guard reads the same contract file and re-checks the banned edges against
``if TYPE_CHECKING:`` blocks, which import-linter has been told to skip. Edges are
*derived from* ``.importlinter`` rather than hardcoded, so a new forbidden contract is
covered the day it lands — the ratchet cannot be out-of-date with the thing it ratchets.

Three edge sources, all one-way "A may not import B": ``forbidden`` contracts,
``independence`` contracts (symmetric, so both directions), and the ``acyclic``
contract's shrink-only ``ignore_imports`` list — see ``_contract_edges`` for why that
last one belongs here more than anywhere else.

Deliberately *not* derived: the ``layers`` tiers contract. Measured, it would add 10
banned pairs and also finds zero hits, so adopting it is cheap — but a tier inversion
hidden in a type-only import is a different enough failure to deserve its own decision
rather than a silent widening here.

Status at introduction: **zero** violations across the 19 ``if TYPE_CHECKING:`` imports
in ``src/quant`` (14 of them quant-internal). This guard is therefore preventive, not
corrective — it is a ratchet against a future escape, and
``test_scanner_flags_an_injected_escape`` is what proves it can actually go red, since
the real scan alone would pass just as happily if the scanner were broken.
"""

from __future__ import annotations

import ast
import configparser
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
CONTRACT = REPO / ".importlinter"
SRC = REPO / "src"
SRC_QUANT = SRC / "quant"

#: (importer package, package it may not import, originating contract name).
Edge = tuple[str, str, str]


def _contract_edges() -> list[Edge]:
    """Derive one-way banned edges from ``.importlinter``.

    Covers ``forbidden``, ``independence`` (symmetric, so both directions), and the
    ``acyclic`` contract's shrink-only ``ignore_imports`` list.
    """
    cfg = configparser.ConfigParser()
    cfg.read(CONTRACT, encoding="utf-8")
    edges: list[Edge] = []
    for section in cfg.sections():
        if not section.startswith("importlinter:contract:"):
            continue
        block = cfg[section]
        ctype = block.get("type", "")
        name = block.get("name", section)
        if ctype == "forbidden":
            sources = block.get("source_modules", "").split()
            targets = block.get("forbidden_modules", "").split()
            edges.extend((s, t, name) for s in sources for t in targets)
        elif ctype == "independence":
            # independence is symmetric: neither module may import the other
            mods = block.get("modules", "").split()
            edges.extend((a, b, name) for a in mods for b in mods if a != b)
        elif ctype.startswith("acyclic"):
            # The shrink-only tolerated couplings. They belong here more than anywhere
            # else: the cheapest *fake* way to shrink that list is to push the import
            # under `if TYPE_CHECKING:` — the cycle vanishes from the runtime graph, the
            # ignore line gets deleted as "done", and the coupling survives untouched.
            # All four are ordinary runtime imports today, so this adds zero hits now and
            # fires precisely on that dishonest shrink.
            for line in block.get("ignore_imports", "").splitlines():
                head, sep, tail = line.partition("->")
                if sep:
                    edges.append(
                        (head.strip(), tail.strip(), f"{name} (shrink-only ignore_imports)")
                    )
    return edges


EDGES: list[Edge] = _contract_edges()


def _is_type_checking_test(node: ast.expr) -> bool:
    """Match ``TYPE_CHECKING``, ``typing.TYPE_CHECKING``, and ``TYPE_CHECKING and ...``.

    ``if not TYPE_CHECKING:`` is deliberately *not* matched — its body is runtime code,
    which import-linter already sees.
    """
    if isinstance(node, ast.Name):
        return node.id == "TYPE_CHECKING"
    if isinstance(node, ast.Attribute):
        return node.attr == "TYPE_CHECKING"
    if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.And):
        return any(_is_type_checking_test(v) for v in node.values)
    return False


def _module_name(path: Path, root: Path) -> tuple[str, bool]:
    """Dotted module name plus whether the file is a package ``__init__``."""
    parts = list(path.relative_to(root).with_suffix("").parts)
    is_pkg = bool(parts) and parts[-1] == "__init__"
    if is_pkg:
        parts.pop()
    return ".".join(parts), is_pkg


def _resolve(node: ast.ImportFrom, importer: str, *, is_pkg: bool) -> str:
    """Resolve a possibly-relative ``from ... import`` to an absolute dotted module.

    ``src/quant`` has no relative imports today; handled anyway so that adding one
    cannot silently punch a hole in the guard.

    A relative import resolves against the *package containing* the importer. For a plain
    module ``pkg.mod`` that means stripping ``mod``, but for a package's own
    ``__init__.py`` it means stripping nothing: ``from . import x`` inside
    ``quant/data/__init__.py`` is ``quant.data.x``, not ``quant.x``. Treating the package
    root like a module strips one component too many, so a banned edge resolves to a
    shorter, unmatched path and slips through — a false *negative*, the one failure mode
    a guard must not have. Pinned by
    ``test_scanner_resolves_relative_imports_from_a_package_root``.
    """
    if not node.level:
        return node.module or ""
    strip = node.level - 1 if is_pkg else node.level
    base = importer.split(".")
    if strip:
        del base[len(base) - strip :]
    return ".".join([*base, node.module]) if node.module else ".".join(base)


def _type_checking_imports(
    tree: ast.Module, importer: str, *, is_pkg: bool
) -> list[tuple[int, str]]:
    """Absolute module names imported *only* under ``if TYPE_CHECKING:``."""
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.If) and _is_type_checking_test(node.test)):
            continue
        # body only: an `else:` branch of a TYPE_CHECKING block is runtime code
        for stmt in node.body:
            for sub in ast.walk(stmt):
                if isinstance(sub, ast.ImportFrom):
                    found.append((sub.lineno, _resolve(sub, importer, is_pkg=is_pkg)))
                elif isinstance(sub, ast.Import):
                    found.extend((sub.lineno, alias.name) for alias in sub.names)
    return found


def _within(module: str, package: str) -> bool:
    return module == package or module.startswith(package + ".")


def scan(root: Path, edges: list[Edge]) -> list[str]:
    """Report ``if TYPE_CHECKING:`` imports that cross a banned edge, as readable hits.

    ``root`` is a source root (the parent of the top-level package), so the anti-example
    below can aim the very same scanner at a synthetic tree.
    """
    hits: list[str] = []
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        importer, is_pkg = _module_name(path, root)
        for lineno, imported in _type_checking_imports(tree, importer, is_pkg=is_pkg):
            for source, target, contract in edges:
                if _within(importer, source) and _within(imported, target):
                    hits.append(
                        f"{path.relative_to(root)}:{lineno}: {importer} -> {imported} "
                        f"(forbidden by '{contract}')"
                    )
    return hits


def test_exclude_type_checking_imports_is_why_this_guard_exists() -> None:
    """If the setting were off, import-linter would cover this and the hole would close."""
    text = CONTRACT.read_text(encoding="utf-8")
    assert "exclude_type_checking_imports = True" in text, (
        "this guard exists because import-linter is told to skip TYPE_CHECKING imports; "
        "if that setting changed, revisit whether this test is still needed"
    )


def test_edges_are_derived_from_the_contract_file() -> None:
    """Guards the guard: a parsing regression would make the scan vacuously pass."""
    assert len(EDGES) >= 5, EDGES
    pairs = {(s, t) for s, t, _ in EDGES}
    # spot-check one forbidden and both directions of the independence contract
    assert ("quant.data", "quant.experiment") in pairs
    assert ("quant.alpha", "quant.broker") in pairs
    assert ("quant.broker", "quant.alpha") in pairs
    # ...and that the shrink-only ignore list is covered, not just the hard contracts
    assert ("quant.config_markets", "quant.data.ingest") in pairs
    assert ("quant.data.options.signals", "quant.macro.overlay") in pairs


def test_type_checking_blocks_are_actually_being_scanned() -> None:
    """Guards the guard: if the AST walk found nothing, violations would be unfindable."""
    total = 0
    for path in sorted(SRC_QUANT.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        importer, is_pkg = _module_name(path, SRC)
        total += len(_type_checking_imports(tree, importer, is_pkg=is_pkg))
    assert total > 10, f"only {total} TYPE_CHECKING imports found — is the walk broken?"


def test_no_forbidden_edge_hides_in_a_type_checking_block() -> None:
    """The real scan. Green today; the point is that it stays green deliberately."""
    hits = scan(SRC, EDGES)
    assert not hits, (
        "a forbidden edge is hidden inside `if TYPE_CHECKING:`, where lint-imports "
        "cannot see it (exclude_type_checking_imports = True). A type-only import "
        "still means the packages cannot ship apart — move the type behind a local "
        "protocol or sink it to a shared lower tier:\n" + "\n".join(hits)
    )


def _write(root: Path, dotted: str, body: str) -> None:
    path = root.joinpath(*dotted.split(".")).with_suffix(".py")
    path.parent.mkdir(parents=True, exist_ok=True)
    for pkg in path.parents:
        if pkg == root:
            break
        (pkg / "__init__.py").touch()
    path.write_text(body, encoding="utf-8")


@pytest.mark.parametrize(
    ("importer", "escape"),
    [
        # the data→experiment edge qs-5aq spent a whole ticket removing
        ("quant.data.sneaky", "from quant.experiment.gates import GateResult"),
        # alpha→broker, banned by both a forbidden and an independence contract
        ("quant.alpha.sneaky", "from quant.broker.base import BaseBroker"),
        # plain `import x` form, not just `from x import y`
        ("quant.alpha.sneaky", "import quant.execution.live"),
        # a shrink-only ignore edge pushed under TYPE_CHECKING — the dishonest way to
        # "close" an ignore_imports line without doing any of the decoupling work
        ("quant.config_markets", "from quant.data.ingest import load_bars"),
    ],
)
def test_scanner_flags_an_injected_escape(tmp_path: Path, importer: str, escape: str) -> None:
    """Anti-example: the guard must go red on a real forbidden edge, or it guards nothing.

    Injected rather than committed, because the repo has no such escape today — and a
    permanently-green assertion is indistinguishable from a broken one without this.
    """
    _write(
        tmp_path,
        importer,
        f"from typing import TYPE_CHECKING\n\nif TYPE_CHECKING:\n    {escape}\n",
    )
    hits = scan(tmp_path, EDGES)
    assert hits, f"scanner missed a TYPE_CHECKING escape: {importer} / {escape}"


def test_scanner_resolves_relative_imports_from_a_package_root(tmp_path: Path) -> None:
    """A relative escape written in a package's own ``__init__.py`` must still be caught.

    ``from ..experiment import gates`` inside ``quant/data/__init__.py`` is
    ``quant.experiment``. Resolving it as if the file were a plain module strips one
    component too many and yields the bare name ``experiment``, which matches no edge —
    the guard would go green on a real violation. ``quant.data.__init__`` is exactly the
    file qs-e1nu.20 just gave a body to, so this stopped being hypothetical in this very
    PR: the front door is now the one package root in the repo most likely to grow a
    type-only import.
    """
    _write(
        tmp_path,
        "quant.data.__init__",
        "from typing import TYPE_CHECKING\n\nif TYPE_CHECKING:\n    from ..experiment import gates\n",
    )
    hits = scan(tmp_path, EDGES)
    assert hits, "relative escape from a package __init__ was mis-resolved and missed"
    assert "quant.data -> quant.experiment" in hits[0], hits


def test_scanner_leaves_sanctioned_type_checking_imports_alone(tmp_path: Path) -> None:
    """Negative control: a type-only import that crosses no banned edge is fine.

    Without this, a scanner that flagged *every* TYPE_CHECKING import would pass the
    anti-example above and still be worthless.
    """
    _write(
        tmp_path,
        "quant.data.fine",
        "from typing import TYPE_CHECKING\n\n"
        "if TYPE_CHECKING:\n"
        "    import pandas as pd\n"
        "    from quant.core.symbols import Symbol\n",
    )
    # runtime (non-TYPE_CHECKING) imports are import-linter's job, not this guard's
    _write(tmp_path, "quant.data.runtime_only", "from quant.core.symbols import Symbol\n")
    assert scan(tmp_path, EDGES) == []


def test_scanner_ignores_the_else_branch(tmp_path: Path) -> None:
    """``else:`` under a TYPE_CHECKING test is runtime code — import-linter's territory.

    Flagging it here would double-report and, worse, mislabel a plain runtime violation
    as a TYPE_CHECKING escape.
    """
    _write(
        tmp_path,
        "quant.data.branching",
        "from typing import TYPE_CHECKING\n\n"
        "if TYPE_CHECKING:\n"
        "    from quant.core.symbols import Symbol\n"
        "else:\n"
        "    from quant.experiment.gates import GateResult\n",
    )
    assert scan(tmp_path, EDGES) == []
