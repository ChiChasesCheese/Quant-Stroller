"""Local structural rubric for new ``src/quant/<pkg>/`` packages.

Enforces the strict third-party bar the Cloud Reviewer is also told to apply
via ``.cursor/BUGBOT.md``:

- design doc under ``docs/superpowers/specs/``
- tests under ``tests/test_<pkg>*``
- docs page that mentions the package
- changelog updated in the same change set (feeds the web console changelog page)
- low coupling: no top-level imports of other ``quant.*`` packages
"""

from __future__ import annotations

import ast
import hashlib
import re
from pathlib import Path

from quant.review.models import ReviewFinding

_PKG_RE = re.compile(r"^src/quant/([A-Za-z_][A-Za-z0-9_]*)/")


def _packages_in_changed(changed: list[str]) -> set[str]:
    pkgs: set[str] = set()
    for path in changed:
        m = _PKG_RE.match(path.replace("\\", "/"))
        if m:
            name = m.group(1)
            if name not in {"__init__", "py"}:
                pkgs.add(name)
    return pkgs


def discover_existing_packages(root: Path, changed: list[str]) -> set[str]:
    """Packages that already had files outside this change set = not new."""
    changed_set = {c.replace("\\", "/") for c in changed}
    existing: set[str] = set()
    base = root / "src" / "quant"
    if not base.is_dir():
        return existing
    for pkg_dir in base.iterdir():
        if not pkg_dir.is_dir() or pkg_dir.name.startswith("_"):
            continue
        for py in pkg_dir.rglob("*.py"):
            rel = str(py.relative_to(root)).replace("\\", "/")
            if rel not in changed_set:
                existing.add(pkg_dir.name)
                break
    return existing


def _has_design(root: Path, pkg: str) -> bool:
    specs = root / "docs" / "superpowers" / "specs"
    if not specs.is_dir():
        return False
    needle = pkg.replace("_", "-")
    for p in specs.glob("*.md"):
        name = p.name.lower()
        if needle in name or pkg.lower() in name:
            return True
    return False


def _has_tests(root: Path, pkg: str) -> bool:
    tests = root / "tests"
    if not tests.is_dir():
        return False
    return any(tests.glob(f"test_{pkg}*.py"))


def _has_docs_page(root: Path, pkg: str, changed: list[str]) -> bool:
    """True if a docs page in the change set (or already on disk) mentions the pkg."""
    docs = root / "docs"
    if not docs.is_dir():
        return False
    tokens = (pkg, f"quant.{pkg}", pkg.replace("_", "-"))
    # Prefer pages touched in this PR; fall back to any docs hit.
    candidates: list[Path] = []
    for c in changed:
        c = c.replace("\\", "/")
        if c.startswith("docs/") and c.endswith(".md"):
            candidates.append(root / c)
    if not candidates:
        candidates = list(docs.rglob("*.md"))
    for path in candidates:
        if not path.is_file():
            continue
        text = path.read_text(errors="ignore")
        if any(tok in text for tok in tokens):
            return True
    return False


def _changelog_updated(changed: list[str]) -> bool:
    return any(c.replace("\\", "/") == "docs/changelog.md" for c in changed)


def _coupling_violations(root: Path, pkg: str) -> list[str]:
    """Return files that top-level-import other quant.* packages."""
    pkg_root = root / "src" / "quant" / pkg
    if not pkg_root.is_dir():
        return []
    bad: list[str] = []
    for py in pkg_root.glob("*.py"):
        try:
            tree = ast.parse(py.read_text())
        except SyntaxError:
            continue
        for node in tree.body:
            mods: list[str] = []
            if isinstance(node, ast.Import):
                mods.extend(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods.append(node.module)
            for mod in mods:
                if not mod.startswith("quant"):
                    continue
                if mod == f"quant.{pkg}" or mod.startswith(f"quant.{pkg}."):
                    continue
                if mod == "quant":
                    continue
                bad.append(str(py.relative_to(root)))
                break
    return bad


def _fid(pr: int, category: str, target: str) -> str:
    return hashlib.sha1(f"rubric|{pr}|{category}|{target}".encode()).hexdigest()[:12]


def check_rubric(
    *,
    root: Path,
    changed: list[str],
    existing_packages: set[str] | None = None,
    pr: int = 0,
) -> list[ReviewFinding]:
    """Return rubric findings for *new* packages + changelog gate for any src change."""
    root = Path(root)
    findings: list[ReviewFinding] = []
    pkgs = _packages_in_changed(changed)
    existing = (
        existing_packages
        if existing_packages is not None
        else discover_existing_packages(root, changed)
    )
    new_pkgs = sorted(pkgs - existing)

    src_touched = any(c.replace("\\", "/").startswith("src/quant/") for c in changed)
    if src_touched and not _changelog_updated(changed):
        findings.append(
            ReviewFinding(
                finding_id=_fid(pr, "changelog", "docs/changelog.md"),
                pr=pr,
                source="rubric",
                severity="major",
                category="changelog",
                title="changelog missing for src/quant change",
                body=(
                    "src/quant changed but docs/changelog.md is not in the same change set. "
                    "Web console changelog page reads this file verbatim — update it in-PR "
                    "(quant.docsgov.changelog hard gate)."
                ),
                path="docs/changelog.md",
                line=None,
                author="rubric",
            )
        )

    for pkg in new_pkgs:
        if not _has_design(root, pkg):
            findings.append(
                ReviewFinding(
                    finding_id=_fid(pr, "design", pkg),
                    pr=pr,
                    source="rubric",
                    severity="blocker",
                    category="design",
                    title=f"new package quant.{pkg} lacks design spec",
                    body=(
                        f"Added src/quant/{pkg}/ without a matching "
                        f"docs/superpowers/specs/*{pkg}* design doc."
                    ),
                    path=f"src/quant/{pkg}",
                    line=None,
                    author="rubric",
                )
            )
        if not _has_tests(root, pkg):
            findings.append(
                ReviewFinding(
                    finding_id=_fid(pr, "test", pkg),
                    pr=pr,
                    source="rubric",
                    severity="blocker",
                    category="test",
                    title=f"new package quant.{pkg} lacks tests",
                    body=f"Expected tests/test_{pkg}*.py for the new module.",
                    path=f"tests/test_{pkg}.py",
                    line=None,
                    author="rubric",
                )
            )
        if not _has_docs_page(root, pkg, changed):
            findings.append(
                ReviewFinding(
                    finding_id=_fid(pr, "docs", pkg),
                    pr=pr,
                    source="rubric",
                    severity="major",
                    category="docs",
                    title=f"new package quant.{pkg} not documented",
                    body=(
                        f"No docs page mentions `{pkg}` / `quant.{pkg}`. "
                        "Register a guide/reference page and link it from mkdocs nav."
                    ),
                    path="docs/",
                    line=None,
                    author="rubric",
                )
            )
        for viol in _coupling_violations(root, pkg):
            findings.append(
                ReviewFinding(
                    finding_id=_fid(pr, "coupling", viol),
                    pr=pr,
                    source="rubric",
                    severity="major",
                    category="coupling",
                    title=f"coupling: {viol} imports other quant.*",
                    body=(
                        f"{viol} top-level-imports another quant.* package. "
                        "New modules must stay low-coupling / high-cohesion "
                        "(prefer stdlib-only like docsgov; inject seams instead)."
                    ),
                    path=viol,
                    line=None,
                    author="rubric",
                )
            )

    return findings
