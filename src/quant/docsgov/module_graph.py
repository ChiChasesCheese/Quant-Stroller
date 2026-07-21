"""AST import graph → mermaid for ``docs/architecture/module-graph.md`` (qs-80r).

Build-time only (mkdocs / CI). Top-level package edges under ``src/quant`` are the
**SoT** for the architecture diagram. DeepWiki / LLM diagrams are narrative, not
contracts. Layer forbid rules live in ``qs-gkh`` (import-linter) — this module only
draws what the tree actually imports.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable
from pathlib import Path

MARKER_BEGIN = "<!-- AUTOGEN:MODULE_GRAPH:BEGIN -->"
MARKER_END = "<!-- AUTOGEN:MODULE_GRAPH:END -->"

# Display tiers for the mermaid subgraph layout (narrative grouping only — not a CI gate).
_TIER_SUBGRAPHS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("foundation", "基础 tier", ("config", "core")),
    ("datatier", "数据 tier(raw/bars/panel 的唯一看门人)", ("data", "vault")),
    ("signal", "信号 tier", ("alpha", "strategy", "macro")),
    ("engine", "验证 tier", ("backtest", "experiment", "risk", "model", "papertrack")),
    ("book", "组合/执行 tier", ("portfolio", "execution", "broker")),
    ("shell", "呈现 tier(薄壳)", ("reports", "web", "scout", "review", "scheduler")),
)

_SIDE_TIER = ("side", "旁路 / 专项轴", ())  # filled dynamically


def discover_packages(src_quant: Path) -> frozenset[str]:
    """Top-level package/module names under ``src/quant`` (dirs + single-file modules)."""
    names: set[str] = set()
    if not src_quant.is_dir():
        return frozenset()
    for p in src_quant.iterdir():
        if p.name.startswith("_") or p.name == "py.typed":
            continue
        if p.is_dir() and (p / "__init__.py").exists():
            names.add(p.name)
        elif p.is_file() and p.suffix == ".py":
            names.add(p.stem)
    return frozenset(names)


def _enclosing_package(py: Path, src_quant: Path) -> tuple[str, ...]:
    """Package parts used as the relative-import anchor (CPython ``package``)."""
    rel = py.relative_to(src_quant)
    if rel.name == "__init__.py":
        return tuple(rel.parent.parts)
    return tuple(rel.parent.parts)


def _file_top(py: Path, src_quant: Path, packages: frozenset[str]) -> str | None:
    rel = py.relative_to(src_quant)
    if not rel.parts:
        return None
    top = rel.parts[0]
    if top.endswith(".py"):
        top = Path(top).stem
    return top if top in packages else None


def _top_of(parts: tuple[str, ...], packages: frozenset[str]) -> str | None:
    if not parts:
        return None
    top = parts[0]
    return top if top in packages else None


def _relative_base(package_parts: tuple[str, ...], level: int) -> tuple[str, ...] | None:
    """Mirror importlib ``package.rsplit('.', level - 1)`` on path parts."""
    if level < 1:
        return package_parts
    trim = level - 1
    if trim > len(package_parts):
        return None
    if trim == 0:
        return package_parts
    return package_parts[:-trim]


def _imports_from_tree(
    tree: ast.AST,
    *,
    package_parts: tuple[str, ...],
    packages: frozenset[str],
) -> set[str]:
    """Return top-level ``quant.<pkg>`` names imported by this file."""
    targets: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if parts[0] == "quant" and len(parts) >= 2:
                    top = _top_of(tuple(parts[1:]), packages)
                    if top:
                        targets.add(top)
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                base = _relative_base(package_parts, node.level)
                if base is None:
                    continue
                if node.module:
                    top = _top_of((*base, *node.module.split(".")), packages)
                    if top:
                        targets.add(top)
                else:
                    for alias in node.names:
                        top = _top_of((*base, alias.name.split(".")[0]), packages)
                        if top:
                            targets.add(top)
                continue
            if node.module and node.module.startswith("quant"):
                parts = node.module.split(".")
                if len(parts) >= 2:
                    top = _top_of(tuple(parts[1:]), packages)
                    if top:
                        targets.add(top)
    return targets


def collect_edges(src_quant: Path) -> frozenset[tuple[str, str]]:
    """Scan ``src_quant`` with AST; return ``(src_pkg, dst_pkg)`` edges (no self-loops)."""
    packages = discover_packages(src_quant)
    edges: set[tuple[str, str]] = set()
    for py in sorted(src_quant.rglob("*.py")):
        if py.name.startswith("."):
            continue
        try:
            tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
        except SyntaxError:
            continue
        src = _file_top(py, src_quant, packages)
        if src is None:
            continue
        package_parts = _enclosing_package(py, src_quant)
        for dst in _imports_from_tree(tree, package_parts=package_parts, packages=packages):
            if dst != src:
                edges.add((src, dst))
    return frozenset(edges)


def render_mermaid(edges: Iterable[tuple[str, str]]) -> str:
    """Render a deterministic flowchart TB mermaid block from package edges."""
    edge_list = sorted(edges)
    nodes = {s for s, _ in edge_list} | {d for _, d in edge_list}
    assigned: set[str] = set()
    lines = ["```mermaid", "flowchart TB"]
    for key, title, members in _TIER_SUBGRAPHS:
        present = [m for m in members if m in nodes]
        if not present:
            continue
        assigned.update(present)
        lines.append(f'    subgraph {key}["{title}"]')
        for m in present:
            lines.append(f"        {m}")
        lines.append("    end")
    side = sorted(nodes - assigned)
    if side:
        key, title, _ = _SIDE_TIER
        lines.append(f'    subgraph {key}["{title}"]')
        for m in side:
            lines.append(f"        {m}")
        lines.append("    end")
    if edge_list:
        lines.append("")
        for src, dst in edge_list:
            lines.append(f"    {src} --> {dst}")
    lines.append("```")
    lines.append("")
    return "\n".join(lines)


def inject_into_markdown(markdown: str, mermaid_block: str) -> str:
    """Replace the region between AUTOGEN markers with ``mermaid_block``."""
    if MARKER_BEGIN not in markdown or MARKER_END not in markdown:
        raise ValueError(
            "module-graph.md missing AUTOGEN:MODULE_GRAPH markers — "
            "refuse to inject (would drift silently)"
        )
    before, rest = markdown.split(MARKER_BEGIN, 1)
    _, after = rest.split(MARKER_END, 1)
    body = mermaid_block if mermaid_block.endswith("\n") else mermaid_block + "\n"
    return f"{before}{MARKER_BEGIN}\n{body}{MARKER_END}{after}"


def generate_mermaid_for_repo(repo_root: Path) -> str:
    """Convenience: collect edges from ``repo_root/src/quant`` and render mermaid."""
    return render_mermaid(collect_edges(repo_root / "src" / "quant"))
