"""inventory — 文档清单与 ownership 元数据闸.

``config/docsgov.json`` 的 ``inventory.pages`` 为每个非豁免页面登记
``{owner, type}`` 元数据。``type`` 驱动 freshness 的默认 review window:

- concept: 60d / reference: 45d / deep: 90d / guide: 60d / idea: 365d
- adr / diary: ∞ (豁免)

检查逻辑:
1. 每个非豁免 docs 页面必须在 inventory 中登记(未登记 → FAIL)
2. 未设 window_days 的页面从 type 默认值推导
3. inventory 本身不 block CI——它是 freshness 的数据源
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from quant.docsgov.refs import Finding

# Per-type default review windows (days). None = exempt from freshness.
TYPE_DEFAULTS: dict[str, int | None] = {
    "concept": 60,
    "reference": 45,
    "deep": 90,
    "guide": 60,
    "idea": 365,
    "architecture": 60,
    "catalog": 90,
    "engineer": 60,
    "quant": 60,
    "adr": None,
    "diary": None,
    "top": 45,
}

# Pages exempt from inventory registration.
INVENTORY_EXEMPT = (
    "docs/changelog.md",
    "docs/diary/",
    "docs/adr/",
    "docs/superpowers/",
    "docs/ideas/_template.md",
    "docs/work-in-flight.md",
)


def _page_type(path: str) -> str:
    """Derive page type from path."""
    if path.startswith("docs/"):
        parts = path.split("/")
        if len(parts) >= 3:
            return parts[1]  # architecture, concepts, deep, etc.
        return "top"
    # Root-level files
    return "top"


def check_inventory(root: Path, config: dict[str, Any]) -> list[Finding]:
    """Verify every non-exempt docs page is registered in inventory."""
    inv = config.get("inventory", {}).get("pages", {})
    doc_globs = config.get("refs", {}).get("doc_globs", ["docs/**/*.md"])
    exempt = tuple(config.get("refs", {}).get("exempt", []) + list(INVENTORY_EXEMPT))

    findings: list[Finding] = []
    seen: set[str] = set()

    for pattern in doc_globs:
        for p in sorted(root.glob(pattern)):
            rel = p.relative_to(root).as_posix()
            if any(rel.startswith(e) for e in exempt):
                continue
            if rel in seen:
                continue
            seen.add(rel)
            if rel not in inv:
                ptype = _page_type(rel)
                findings.append(
                    Finding(
                        rel,
                        "inventory-missing",
                        rel,
                        f"page not in inventory — add to config/docsgov.json inventory.pages "
                        f'with "owner" and "type" (detected type: {ptype})',
                    )
                )
    return findings


def get_type_window(config: dict[str, Any], path: str) -> int | None:
    """Return review window for a page: per-page override > per-type default > None (exempt)."""
    inv = config.get("inventory", {}).get("pages", {})
    page = inv.get(path, {})
    explicit = page.get("window_days")
    if explicit is not None:
        return int(explicit)
    ptype = page.get("type", _page_type(path))
    return TYPE_DEFAULTS.get(ptype)


def get_owner(config: dict[str, Any], path: str) -> str:
    """Return owner for a page, or 'unassigned'."""
    inv = config.get("inventory", {}).get("pages", {})
    page: dict[str, Any] = inv.get(path, {})
    return str(page.get("owner", "unassigned"))
