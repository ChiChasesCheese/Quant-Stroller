"""refs — the hard gate for existence of backticked references (the deterministic drift-detection core of docsgov).

Extracts three kinds of machine-verifiable references from **inline** backticks in markdown and
checks each against the current repo:

- file paths: ``src/... scripts/... config/...`` etc. -> must exist on disk;
- module paths: ``quant.a.b`` / ``quant.a.b.attr`` -> the source file must exist, and the tail
  attribute is verified with ast (top-level def/class/assignment), never importing the checked code;
- CLI subcommands: ``quant <cmd>`` -> compared with the registered commands ast-parsed out of
  ``src/quant/cli.py``.

Conservative matching: placeholders (<>/{}/*), URLs and fenced code blocks (teaching examples)
are always skipped; the remaining false positives go into the allowlist in config/docsgov.json,
each with a reason.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_INLINE_CODE = re.compile(r"`([^`\n]+)`")
_FENCE = re.compile(r"^(```|~~~)")
_PLACEHOLDER = re.compile(r"[<>{}*]")
_PATH = re.compile(
    r"^(?:src|scripts|research|config|docs|tests|market_data|qlib_lab|frontend|mkdocs_hooks)"
    r"/[\w\-./]+\.[A-Za-z0-9]{1,7}$"
)
_MODULE = re.compile(r"^quant(?:\.[A-Za-z_][A-Za-z0-9_]*)+$")
_CLI = re.compile(r"^(?:uv run )?quant ([a-z][a-z0-9-]+)(?:\s|$)")


@dataclass(frozen=True)
class Ref:
    kind: str  # "path" | "module" | "cli"
    target: str


@dataclass(frozen=True)
class Finding:
    doc: str
    kind: str
    target: str
    detail: str


def scan_refs(text: str) -> list[Ref]:
    """Extract verifiable refs from markdown, skipping fenced blocks and placeholders."""
    refs: list[Ref] = []
    in_fence = False
    for line in text.split("\n"):
        if _FENCE.match(line.strip()):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        for raw in _INLINE_CODE.findall(line):
            token = raw.strip()
            if _PLACEHOLDER.search(token) or "://" in token:
                continue
            if _PATH.match(token):
                refs.append(Ref("path", token))
                continue
            if _MODULE.match(token):
                refs.append(Ref("module", token))
                continue
            m = _CLI.match(token)
            if m:
                refs.append(Ref("cli", m.group(1)))
    return refs


def cli_commands_from_ast(cli_py: Path) -> set[str]:
    """Every registered ``quant`` subcommand — via ast, never by importing.

    Since qs-e1nu.11 ``cli.py`` is a loader that names no command; the commands live in
    each owning package's ``commands.py``. So this scans the loader **and** its sibling
    tree. Reading only ``cli.py`` would silently return the empty set and quietly stop
    checking every ``quant <cmd>`` reference in the docs — a green gate guarding nothing.
    """
    files = [cli_py, *sorted(cli_py.parent.rglob("commands.py"))]
    names: set[str] = set()
    for f in files:
        if f.is_file():
            names |= _commands_declared_in(f)
    return names


def _commands_declared_in(py: Path) -> set[str]:
    """Names introduced by ``@*.command(...)`` / ``@*.group(...)`` decorators in one file."""
    tree = ast.parse(py.read_text())
    names: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        for dec in node.decorator_list:
            if not isinstance(dec, ast.Call):
                continue
            fn = dec.func
            # Groups (`@cli.group("openbb")`) are first-level subcommands too —
            # docs write `quant openbb probe`; the captured token is `openbb`.
            is_cmd_or_group = isinstance(fn, ast.Attribute) and fn.attr in {
                "command",
                "group",
            }
            if not is_cmd_or_group:
                continue
            explicit = [a.value for a in dec.args if isinstance(a, ast.Constant)]
            names.add(str(explicit[0]) if explicit else node.name.replace("_", "-"))
    return names


def _module_exists(root: Path, module: str) -> tuple[bool, str]:
    """Resolve ``quant.a.b[.attr]``: longest prefix that is a real file/package; a single
    trailing residue must be a top-level symbol (ast) of that file."""
    parts = module.split(".")
    for cut in range(len(parts), 0, -1):
        base = root / "src" / Path(*parts[:cut])
        candidates = [base.with_suffix(".py"), base / "__init__.py"]
        hit = next((c for c in candidates if c.is_file()), None)
        if hit is None:
            continue
        residue = parts[cut:]
        if not residue:
            return True, ""
        if len(residue) > 1:
            return (
                False,
                f"{'.'.join(parts[:cut])} exists but residue {'.'.join(residue)!r} is not a single symbol",
            )
        return _has_symbol(hit, residue[0]), f"symbol {residue[0]!r} not found in {hit.name}"
    return False, "no source file for any module prefix"


def _has_symbol(py_file: Path, name: str) -> bool:
    tree = ast.parse(py_file.read_text())
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name == name:
                return True
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == name:
                    return True
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.target.id == name:
                return True
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if (alias.asname or alias.name.split(".")[0]) == name:
                    return True
    return False


def verify_refs(
    refs: list[Ref],
    root: Path,
    cli_commands: set[str],
    *,
    doc: str,
    allow: set[str] | None = None,
) -> list[Finding]:
    allow = allow or set()
    findings: list[Finding] = []
    for ref in dict.fromkeys(refs):  # de-dup, keep order
        if ref.target in allow:
            continue
        if ref.kind == "path":
            if not (root / ref.target).exists():
                findings.append(Finding(doc, "path", ref.target, "file does not exist"))
        elif ref.kind == "module":
            ok, why = _module_exists(root, ref.target)
            if not ok:
                findings.append(Finding(doc, "module", ref.target, why))
        elif ref.kind == "cli" and ref.target not in cli_commands:
            findings.append(Finding(doc, "cli", ref.target, "not a registered `quant` subcommand"))
    return findings


def check_repo_refs(root: Path, config: dict[str, Any]) -> list[Finding]:
    """Walk the configured doc set and verify every ref. Config keys (refs.*):
    ``doc_globs`` / ``exempt`` (glob prefixes of historical pages) / ``allow``."""
    cfg = config.get("refs", {})
    cli = cli_commands_from_ast(root / "src/quant/cli.py")
    allow = set(cfg.get("allow", []))
    exempt = tuple(cfg.get("exempt", []))
    findings: list[Finding] = []
    seen: set[Path] = set()
    for pattern in cfg.get("doc_globs", []):
        for p in sorted(root.glob(pattern)):
            rel = p.relative_to(root).as_posix()
            if p in seen or any(rel.startswith(e) for e in exempt):
                continue
            seen.add(p)
            findings.extend(verify_refs(scan_refs(p.read_text()), root, cli, doc=rel, allow=allow))
    return findings
