"""AST module map — "what is each module for, who still calls it" (qs-6yyk.27).

Companion to ``module_graph.py`` (which draws *edges* between top-level packages).
This module answers the question a shrink pass keeps getting wrong: **"0 static
importers" is not the same as "dead code"**. Agents routinely ``import
quant.some.tool`` ad hoc from a throwaway script, get one answer, and leave no trace
in git history — the AST importer count reads 0 forever, but the module is a
**capability**, not a corpse. This generator makes that distinction visible per
module via a ``role`` tag (see ``classify_role``) instead of leaving it to be
re-litigated by hand every shrink pass.

Role precedence (first match wins — see ``classify_role``):

1. ``entry``   — wired into a real entry point: ``quant.cli`` COMMAND_MODULES/`main`,
   a FastAPI router ``include_router``-ed in ``web/app.py``, or a ``python -m
   quant.<x>`` invocation in ``.githooks/`` / ``.github/workflows/``.
2. ``kernel``  — lives under ``quant.core`` / ``quant.config`` / ``quant.config_markets``
   / ``quant.probes``: foundational regardless of who imports it.
3. ``private`` — file stem starts with ``_`` (excluding ``__init__``/``__main__``).
4. ``wired``   — ≥1 importer under ``src/quant`` whose *top-level package* differs
   from this module's (i.e. a real cross-package dependency).
5. ``tool``    — 0 such importers, but it has its own dedicated test file
   (``tests/**/test_<stem>.py``) or a real module-level docstring describing a
   capability. **This is the "ad hoc invoked, no importer, not dead" bucket the
   ticket exists to protect** — mark it "callable ad hoc" (「可临场调用」), don't delete it.
6. ``test-only`` — 0 cross-package src importers, but ``tests/`` imports it directly.
7. ``research-support`` — 0 cross-package src importers, but ``research/`` imports it.
8. ``tool`` (fallback) — nothing imports it anywhere and it has no docstring either.
   Still tagged ``tool``, not silently dropped — a human should look, not a shrink
   script.

Stdlib + ``ast`` only, and only ever imports sibling ``quant.docsgov`` modules
(enforced by ``tests/docsgov/test_docsgov_module.py``) — never quant runtime code,
so this stays safe to run over a repo that doesn't even ``uv sync``.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path

from quant.docsgov.module_graph import discover_packages
from quant.docsgov.refs import Finding

MARKER_BEGIN = "<!-- AUTOGEN:MODULE_MAP:BEGIN -->"
MARKER_END = "<!-- AUTOGEN:MODULE_MAP:END -->"

PAGE_PATH = "docs/architecture/module-map.md"

# quant.core / config / config_markets / probes: foundational regardless of importers.
KERNEL_PACKAGES = frozenset({"core", "config", "config_markets", "probes"})

# Mirrors module_graph._TIER_SUBGRAPHS grouping (duplicated, not imported, to avoid
# depending on a private name across files) so the two pages read as one narrative.
_TIER_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("基础 tier", ("config", "core")),
    ("数据 tier(raw/bars/panel 的唯一看门人)", ("data", "vault")),
    ("信号 tier", ("alpha", "strategy", "macro")),
    ("验证 tier", ("backtest", "experiment", "risk", "model", "papertrack")),
    ("组合/执行 tier", ("portfolio", "execution", "broker")),
    ("呈现 tier(薄壳)", ("reports", "web", "scout", "review", "scheduler")),
)

# One curated one-liner per top-level package/module (dir w/ __init__.py, or a
# single top-level .py file) — written by hand from docs/architecture/module-graph.md
# + each module's own docstring, for the ~29 top-level names discover_packages()
# returns plus the "quant" root package itself.
PACKAGE_BLURBS: dict[str, str] = {
    "quant": "顶层包初始化 —— re-export 面,无实质职责",
    "config": "pydantic-settings + config/*.yaml 读取",
    "config_markets": "market_config() —— config/markets/*.yaml 市场规则读取",
    "core": "Symbol / 交易日历 / MarketStructure / audit(GateResult+Severity)",
    "data": "DataSource ABC + 各 vendor 源 + BarStore 存储 + 质量体检 + PIT universe",
    "vault": "因子/策略/book 研究工件库(parquet+meta)",
    "alpha": "Factor ABC + 横截面因子 + 公式编译闸 + 生成器",
    "strategy": "Strategy ABC(引擎无关信号)+ 出场管理 ExitPolicy",
    "macro": "宏观派生指标(term spread/VRP)+ regime overlay",
    "backtest": "VectorEngine(研究闸)+ NautilusEngine(执行闸)+ 成本模型",
    "experiment": "run_experiment + ledger + promote + DecayMonitor",
    "papertrack": "前推纸面轨迹(BookSpec / run_track)",
    "risk": "因子风险模型 F1-F5",
    "model": "弱信号集成",
    "portfolio": "协方差/构造/pod allocate;纯变换 core.trades_from_weights",
    "execution": "LiveEngine.tick",
    "broker": "BaseBroker + Router + RiskManager",
    "reports": "UI 无关报表",
    "web": "FastAPI + React 研究台",
    "scout": "洞见采集 → triage → bd",
    "scheduler": "daily health/reconcile/decay patrol",
    "review": "Cloud Review 闭环",
    "app": "Streamlit legacy dashboard(降级备份,主力已转 web/)",
    "cli": "quant 统一 CLI 入口(RegistryGroup 按需 import 各包 commands)",
    "docsgov": "文档治理机器闸:refs/inventory/freshness/impact/changelog/preamble + 模块图/模块地图生成器",
    "factortiming": "高维因子择时(复现 Lehnherr, Mehta & Nagel 2025)",
    "notify": "通知 fan-out(freqtrade rpc/webhook 对标)",
    "probes": "缺陷主张必须携带可执行探针(ADR-0012)机制层",
    "sentiment": "情绪序列的纯因果变换(sentiment factorization)",
    "sit": "SIT —— Signature-Informed Transformer 资产配置复现(复现评估)",
}

_TEST_NAME = re.compile(r"^test_(?P<stem>.+)\.py$|^(?P<stem2>.+)_test\.py$")
_PYTHON_DASH_M = re.compile(r"python3?\s+-m\s+(quant(?:\.[A-Za-z0-9_]+)+)")


@dataclass(frozen=True)
class ModuleInfo:
    dotted: str
    package: str
    rel_path: str
    loc: int
    summary: str
    public_count: int
    src_importers: int
    test_importers: int
    research_importers: int
    scripts_importers: int
    role: str
    entry: str


def dotted_name(py: Path, src_quant: Path) -> str:
    """``src/quant/data/base.py`` -> ``quant.data.base``; ``__init__.py`` -> the package itself."""
    rel = py.relative_to(src_quant)
    parts = list(rel.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(["quant", *parts]) if parts else "quant"


def _top_package_of_path(py: Path, src_quant: Path, packages: frozenset[str]) -> str:
    top = py.relative_to(src_quant).parts[0]
    if top.endswith(".py"):
        top = Path(top).stem
    return top if top in packages else "quant"


def _top_package_of_dotted(dotted: str, packages: frozenset[str]) -> str:
    parts = dotted.split(".")
    if len(parts) < 2:
        return "quant"
    return parts[1] if parts[1] in packages else "quant"


def _first_line(doc: str) -> str:
    line = doc.strip().splitlines()[0].strip().replace("|", "\\|")
    return line if len(line) <= 140 else line[:137].rstrip() + "..."


def _summary(tree: ast.Module) -> tuple[str, bool]:
    """(first-line summary, is_true_module_docstring — fallback to class/def doesn't count)."""
    doc = ast.get_docstring(tree)
    if doc and doc.strip():
        return _first_line(doc), True
    for node in tree.body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            d = ast.get_docstring(node)
            if d and d.strip():
                return _first_line(d), False
    return "—", False


def _public_count(tree: ast.Module) -> int:
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if (
                    isinstance(t, ast.Name)
                    and t.id == "__all__"
                    and isinstance(node.value, (ast.List, ast.Tuple, ast.Set))
                ):
                    return len(node.value.elts)
    count = 0
    for node in tree.body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if not node.name.startswith("_"):
                count += 1
        elif isinstance(node, ast.Assign):
            count += sum(
                1 for t in node.targets if isinstance(t, ast.Name) and not t.id.startswith("_")
            )
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and not node.target.id.startswith("_")
        ):
            count += 1
    return count


def classify_role(
    *,
    is_entry: bool,
    top_package: str,
    stem: str,
    src_importers: int,
    test_importers: int,
    research_importers: int,
    has_dedicated_test: bool,
    has_module_docstring: bool,
) -> str:
    """Pure role classifier — see the module docstring for the precedence table."""
    if is_entry:
        return "entry"
    if top_package in KERNEL_PACKAGES:
        return "kernel"
    if stem.startswith("_") and stem not in {"__init__", "__main__"}:
        return "private"
    if src_importers > 0:
        return "wired"
    if has_dedicated_test or has_module_docstring:
        return "tool"
    if test_importers > 0:
        return "test-only"
    if research_importers > 0:
        return "research-support"
    return "tool"


def _relative_base(enclosing_parts: tuple[str, ...], level: int) -> tuple[str, ...] | None:
    """Mirror importlib's relative-import base resolution (same recipe as module_graph)."""
    if level < 1:
        return enclosing_parts
    trim = level - 1
    if trim > len(enclosing_parts):
        return None
    return enclosing_parts if trim == 0 else enclosing_parts[:-trim]


def _longest_module_match(parts: tuple[str, ...], modules: set[str]) -> str | None:
    for cut in range(len(parts), 0, -1):
        candidate = ".".join(parts[:cut])
        if candidate in modules:
            return candidate
    return None


def _module_refs_in_file(
    py: Path, *, src_quant: Path, all_modules: set[str], is_in_src_quant: bool
) -> set[str]:
    """Every ``quant.*`` module dotted name this file references (absolute or relative)."""
    try:
        tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
    except (SyntaxError, UnicodeDecodeError, OSError):
        return set()
    enclosing = py.relative_to(src_quant).parent.parts if is_in_src_quant else None
    refs: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = tuple(alias.name.split("."))
                if parts[0] != "quant" or len(parts) < 2:
                    continue
                m = _longest_module_match(parts, all_modules)
                if m:
                    refs.add(m)
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                if enclosing is None:
                    continue
                base = _relative_base(enclosing, node.level)
                if base is None:
                    continue
                base_dotted = ("quant", *base)
                if node.module:
                    m = _longest_module_match(
                        base_dotted + tuple(node.module.split(".")), all_modules
                    )
                    if m:
                        refs.add(m)
                else:
                    for alias in node.names:
                        m = _longest_module_match((*base_dotted, alias.name), all_modules)
                        if m:
                            refs.add(m)
                continue
            if node.module and (node.module == "quant" or node.module.startswith("quant.")):
                mod_parts = tuple(node.module.split("."))
                for alias in node.names:
                    m = _longest_module_match((*mod_parts, alias.name), all_modules)
                    if m is None:
                        m = _longest_module_match(mod_parts, all_modules)
                    if m:
                        refs.add(m)
    return refs


def _dedicated_test_stems(tests_dir: Path) -> set[str]:
    stems: set[str] = set()
    if not tests_dir.is_dir():
        return stems
    for p in tests_dir.rglob("*.py"):
        m = _TEST_NAME.match(p.name)
        if m:
            stem = m.group("stem") or m.group("stem2")
            if stem:
                stems.add(stem)
    return stems


def _cli_command_modules(cli_py: Path) -> tuple[str, ...]:
    """AST-extract the ``COMMAND_MODULES`` tuple literal — never import ``quant.cli``."""
    if not cli_py.is_file():
        return ()
    tree = ast.parse(cli_py.read_text(encoding="utf-8"))
    for node in tree.body:
        names: list[str] = []
        value: ast.expr | None = None
        if isinstance(node, ast.Assign):
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
            value = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names = [node.target.id]
            value = node.value
        if "COMMAND_MODULES" in names and isinstance(value, (ast.Tuple, ast.List)):
            return tuple(
                elt.value
                for elt in value.elts
                if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
            )
    return ()


def _web_router_modules(repo_root: Path) -> dict[str, str]:
    """dotted router module -> note, from ``app.include_router(<name>.router, ...)`` in web/app.py."""
    app_py = repo_root / "src/quant/web/app.py"
    if not app_py.is_file():
        return {}
    tree = ast.parse(app_py.read_text(encoding="utf-8"))
    local_to_dotted: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "quant.web.routers":
            for alias in node.names:
                local_to_dotted[alias.asname or alias.name] = f"quant.web.routers.{alias.name}"
    result: dict[str, str] = {}
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "include_router"
            and node.args
        ):
            continue
        arg0 = node.args[0]
        if isinstance(arg0, ast.Attribute) and isinstance(arg0.value, ast.Name):
            dotted = local_to_dotted.get(arg0.value.id)
            if not dotted:
                continue
            prefix: str | None = next(
                (
                    kw.value.value
                    for kw in node.keywords
                    if kw.arg == "prefix"
                    and isinstance(kw.value, ast.Constant)
                    and isinstance(kw.value.value, str)
                ),
                None,
            )
            result[dotted] = (
                f"FastAPI router included in `web/app.py`(`{prefix}`)"
                if prefix
                else ("FastAPI router included in `web/app.py`")
            )
    return result


def _hook_entry_modules(repo_root: Path, all_modules: set[str]) -> dict[str, str]:
    """dotted module -> note, from ``python -m quant.<x>`` in .githooks/ or .github/workflows/."""
    result: dict[str, str] = {}
    candidates: list[Path] = []
    hooks_dir = repo_root / ".githooks"
    workflows_dir = repo_root / ".github/workflows"
    if hooks_dir.is_dir():
        candidates += sorted(p for p in hooks_dir.iterdir() if p.is_file())
    if workflows_dir.is_dir():
        candidates += sorted(workflows_dir.glob("*.yml")) + sorted(workflows_dir.glob("*.yaml"))
    for f in candidates:
        try:
            text = f.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for m in _PYTHON_DASH_M.finditer(text):
            dotted = m.group(1)
            target = dotted + ".__main__" if (dotted + ".__main__") in all_modules else dotted
            if target in all_modules:
                rel = f.relative_to(repo_root).as_posix()
                result[target] = f"hook entry (`python -m {dotted}` in `{rel}`)"
    return result


_RUNTIME_CALLER_DIRS = ("scheduler", "papertrack")


def _runtime_caller_note(importer_paths: set[Path], src_quant: Path) -> str | None:
    """Informative-only: is this module imported directly by scheduler/papertrack/execution.engine?"""
    callers: set[str] = set()
    for p in importer_paths:
        rel = p.relative_to(src_quant)
        if rel.parts and rel.parts[0] in _RUNTIME_CALLER_DIRS:
            callers.add(rel.parts[0])
        elif rel.parts[:2] == ("execution", "engine.py"):
            callers.add("execution.engine")
    return "runtime caller: " + ", ".join(sorted(callers)) if callers else None


def collect_modules(repo_root: Path) -> list[ModuleInfo]:
    """Walk ``src/quant/**/*.py``; return one ``ModuleInfo`` per module, deterministic order."""
    src_quant = repo_root / "src" / "quant"
    packages = discover_packages(src_quant)
    module_paths: dict[str, Path] = {
        dotted_name(py, src_quant): py for py in sorted(src_quant.rglob("*.py"))
    }
    all_modules = set(module_paths)

    # COMMAND_MODULES literals are already fully-qualified (e.g. "quant.backtest.commands") —
    # do not re-prefix with "quant." or every entry silently fails to match (qs-6yyk.27 review).
    cli_entry = set(_cli_command_modules(src_quant / "cli.py")) | {"quant.cli"}
    web_entry = _web_router_modules(repo_root)
    hook_entry = _hook_entry_modules(repo_root, all_modules)
    dedicated_test_stems = _dedicated_test_stems(repo_root / "tests")

    src_importers: dict[str, set[Path]] = {m: set() for m in all_modules}
    test_importers: dict[str, set[Path]] = {m: set() for m in all_modules}
    research_importers: dict[str, set[Path]] = {m: set() for m in all_modules}
    scripts_importers: dict[str, set[Path]] = {m: set() for m in all_modules}

    scan_roots = (
        ("src", src_quant, True),
        ("tests", repo_root / "tests", False),
        ("research", repo_root / "research", False),
        ("scripts", repo_root / "scripts", False),
    )
    for kind, root, in_src in scan_roots:
        if not root.is_dir():
            continue
        for py in sorted(root.rglob("*.py")):
            refs = _module_refs_in_file(
                py, src_quant=src_quant, all_modules=all_modules, is_in_src_quant=in_src
            )
            if not refs:
                continue
            if kind == "src":
                importer_top = _top_package_of_path(py, src_quant, packages)
                for target in refs:
                    if importer_top != _top_package_of_dotted(target, packages):
                        src_importers[target].add(py)
            elif kind == "tests":
                for target in refs:
                    test_importers[target].add(py)
            elif kind == "research":
                for target in refs:
                    research_importers[target].add(py)
            else:
                for target in refs:
                    scripts_importers[target].add(py)

    infos: list[ModuleInfo] = []
    for dotted, py in sorted(module_paths.items()):
        try:
            text = py.read_text(encoding="utf-8")
            tree = ast.parse(text, filename=str(py))
        except (SyntaxError, UnicodeDecodeError, OSError):
            text, tree = "", ast.parse("")
        loc = len(text.splitlines())
        summary, has_doc = _summary(tree)
        public_count = _public_count(tree)
        stem = py.stem
        top_pkg = _top_package_of_path(py, src_quant, packages)

        entry_bits: list[str] = []
        if dotted in cli_entry:
            entry_bits.append(
                "CLI entry (`pyproject.toml [project.scripts]` / `quant.cli:main`)"
                if dotted == "quant.cli"
                else "CLI entry (`quant.cli.COMMAND_MODULES`)"
            )
        if dotted in web_entry:
            entry_bits.append(web_entry[dotted])
        if dotted in hook_entry:
            entry_bits.append(hook_entry[dotted])
        runtime_note = _runtime_caller_note(src_importers[dotted], src_quant)
        if runtime_note:
            entry_bits.append(runtime_note)
        is_entry = any(dotted in d for d in (cli_entry, web_entry, hook_entry))

        role = classify_role(
            is_entry=is_entry,
            top_package=top_pkg,
            stem=stem,
            src_importers=len(src_importers[dotted]),
            test_importers=len(test_importers[dotted]),
            research_importers=len(research_importers[dotted]),
            has_dedicated_test=stem in dedicated_test_stems,
            has_module_docstring=has_doc,
        )

        infos.append(
            ModuleInfo(
                dotted=dotted,
                package=top_pkg,
                rel_path=py.relative_to(repo_root).as_posix(),
                loc=loc,
                summary=summary,
                public_count=public_count,
                src_importers=len(src_importers[dotted]),
                test_importers=len(test_importers[dotted]),
                research_importers=len(research_importers[dotted]),
                scripts_importers=len(scripts_importers[dotted]),
                role=role,
                entry="; ".join(entry_bits) if entry_bits else "—",
            )
        )
    return infos


_ROLE_ORDER = ("entry", "kernel", "wired", "tool", "research-support", "test-only", "private")


def render_markdown(repo_root: Path) -> str:
    """Deterministic markdown table (grouped by package) — the AUTOGEN block body."""
    modules = collect_modules(repo_root)
    by_package: dict[str, list[ModuleInfo]] = {}
    for m in modules:
        by_package.setdefault(m.package, []).append(m)

    role_counts = {r: 0 for r in _ROLE_ORDER}
    for m in modules:
        role_counts[m.role] = role_counts.get(m.role, 0) + 1
    summary_line = " · ".join(f"{r} {role_counts[r]}" for r in _ROLE_ORDER if role_counts[r])
    lines = [f"**汇总**:{summary_line}(共 {len(modules)} 个模块)。", ""]

    grouped_packages = {p for _, members in _TIER_GROUPS for p in members}
    side_packages = sorted(p for p in by_package if p not in grouped_packages)
    groups = [*_TIER_GROUPS, ("旁路 / 专项轴", tuple(side_packages))]

    for title, members in groups:
        present = [p for p in members if p in by_package]
        if not present:
            continue
        lines.append(f"### {title}")
        lines.append("")
        for pkg in present:
            blurb = PACKAGE_BLURBS.get(pkg, "(无 curated 简介 — 补 PACKAGE_BLURBS)")
            header = "`quant`" if pkg == "quant" else f"`quant.{pkg}`"
            lines.append(f"**{header}** —— {blurb}")
            lines.append("")
            lines.append(
                "| 模块 | LOC | role | 职责(一句话) | 谁在用(src/tests/research/scripts) | 入口 |"
            )
            lines.append("|---|---|---|---|---|---|")
            for m in sorted(by_package[pkg], key=lambda x: x.dotted):
                who = (
                    f"src:{m.src_importers} · tests:{m.test_importers} · "
                    f"research:{m.research_importers} · scripts:{m.scripts_importers}"
                )
                lines.append(
                    f"| `{m.dotted}` | {m.loc} | {m.role} | {m.summary} | {who} | {m.entry} |"
                )
            lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


def inject_into_markdown(page_text: str, table: str) -> str:
    if MARKER_BEGIN not in page_text or MARKER_END not in page_text:
        raise ValueError(
            "module-map.md missing AUTOGEN:MODULE_MAP markers — refuse to inject (would drift silently)"
        )
    before, rest = page_text.split(MARKER_BEGIN, 1)
    _, after = rest.split(MARKER_END, 1)
    body = table if table.endswith("\n") else table + "\n"
    return f"{before}{MARKER_BEGIN}\n{body}{MARKER_END}{after}"


def write_module_map(repo_root: Path) -> Path:
    """Regenerate the committed page in place — what ``module-map --write`` does."""
    page = repo_root / PAGE_PATH
    table = render_markdown(repo_root)
    page.write_text(inject_into_markdown(page.read_text(encoding="utf-8"), table), encoding="utf-8")
    return page


def _diff_hint(committed: str, fresh: str) -> str:
    c_lines, f_lines = committed.splitlines(), fresh.splitlines()
    if len(c_lines) != len(f_lines):
        return f"committed has {len(c_lines)} lines, fresh render has {len(f_lines)} lines."
    for i, (a, b) in enumerate(zip(c_lines, f_lines, strict=True)):
        if a != b:
            return f"first diff at line {i + 1}: committed={a!r} fresh={b!r}"
    return "content differs (identical line count, no line-level diff found)."


def check_module_map(repo_root: Path) -> list[Finding]:
    """Same comparison ``--check`` runs: committed AUTOGEN block vs a fresh AST render."""
    page = repo_root / PAGE_PATH
    if not page.is_file():
        return [
            Finding(
                PAGE_PATH,
                "module-map-stale",
                PAGE_PATH,
                "page missing — run `uv run python -m quant.docsgov module-map --write`",
            )
        ]
    text = page.read_text(encoding="utf-8")
    if MARKER_BEGIN not in text or MARKER_END not in text:
        return [
            Finding(PAGE_PATH, "module-map-stale", PAGE_PATH, "missing AUTOGEN:MODULE_MAP markers")
        ]
    committed = text.split(MARKER_BEGIN, 1)[1].split(MARKER_END, 1)[0].strip("\n")
    fresh = render_markdown(repo_root).strip("\n")
    if committed == fresh:
        return []
    hint = _diff_hint(committed, fresh)
    return [
        Finding(
            PAGE_PATH,
            "module-map-stale",
            "AUTOGEN block",
            "committed table is stale vs AST — regenerate via "
            f"`uv run python -m quant.docsgov module-map --write`. {hint}",
        )
    ]
