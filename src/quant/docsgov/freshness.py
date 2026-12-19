"""freshness — the review-deadline gate for shipped-state pages (registry + inventory defaults).

Two data sources are merged:
1. ``freshness.pages`` explicit registration (manual, precise control) — carries a window_days override;
2. ``inventory.pages`` auto-discovery (new pages need no manual registration) — window derived from type.

Past the window -> WARN; past 2x the window or page missing -> FAIL. History pages
(diary/adr/changelog) are naturally exempt.
auto-touch: when a PR changes a shipped-state page, its last_reviewed is refreshed automatically.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from quant.docsgov.inventory import get_owner, get_type_window
from quant.docsgov.refs import Finding


def _build_page_list(root: Path, config: dict[str, Any]) -> list[dict[str, Any]]:
    """Merge freshness.pages (explicit) with inventory-derived pages."""
    explicit = config.get("freshness", {}).get("pages", [])
    seen = {p["path"] for p in explicit}
    result = list(explicit)

    # Add inventory pages that aren't explicitly registered
    inv = config.get("inventory", {}).get("pages", {})
    for path in inv:
        if path in seen:
            continue
        window = get_type_window(config, path)
        if window is None:
            continue  # exempt type (adr, diary)
        if not (root / path).is_file():
            continue
        result.append(
            {
                "path": path,
                "window_days": window,
                "_source": "inventory",
            }
        )
    return result


def check_freshness(
    root: Path, cfg: dict[str, Any], *, now: datetime | None = None
) -> list[Finding]:
    now = now or datetime.now(tz=UTC)
    findings: list[Finding] = []
    pages = _build_page_list(root, cfg)

    for page in pages:
        path = str(page["path"])
        window = int(page.get("window_days", 45))
        owner = get_owner(cfg, path)

        if not (root / path).is_file():
            findings.append(
                Finding(
                    path,
                    "freshness-fail",
                    path,
                    "registered current-state page does not exist",
                )
            )
            continue

        reviewed_str = page.get("last_reviewed")
        if not reviewed_str:
            # Never reviewed — treat as 2x+ stale
            findings.append(
                Finding(
                    path,
                    "freshness-fail",
                    path,
                    f"owner: {owner} — never reviewed (no last_reviewed date). "
                    f"Run `python -m quant.docsgov touch {path}` after audit.",
                )
            )
            continue

        reviewed = datetime.fromisoformat(str(reviewed_str)).replace(tzinfo=UTC)
        age = (now - reviewed).days

        if age > 2 * window:
            findings.append(
                Finding(
                    path,
                    "freshness-fail",
                    path,
                    f"owner: {owner} — last reviewed {age}d ago "
                    f"(> 2x window of {window}d). Re-audit, then touch.",
                )
            )
        elif age > window:
            findings.append(
                Finding(
                    path,
                    "freshness-warn",
                    path,
                    f"owner: {owner} — last reviewed {age}d ago (window {window}d)",
                )
            )
    return findings


def touch_page(config_file: Path, path: str, *, now: datetime | None = None) -> None:
    """Stamp ``last_reviewed = today`` for one registered page (after a real review)."""
    now = now or datetime.now(tz=UTC)
    data = json.loads(config_file.read_text())

    # Try freshness.pages first
    pages = data.get("freshness", {}).get("pages", [])
    hits = [p for p in pages if p.get("path") == path]
    if hits:
        for p in hits:
            p["last_reviewed"] = now.date().isoformat()
        config_file.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
        return

    # If not in freshness but in inventory, add it
    inv = data.get("inventory", {}).get("pages", {})
    if path in inv:
        if "freshness" not in data:
            data["freshness"] = {"pages": []}
        data["freshness"]["pages"].append({"path": path, "last_reviewed": now.date().isoformat()})
        config_file.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
        return

    raise KeyError(f"{path!r} is not registered in inventory or freshness")


def touch_all_reviewed(
    config_file: Path, *, now: datetime | None = None, root: Path | None = None
) -> int:
    """Touch all freshness-registered + inventory-derived pages. Returns count."""
    now = now or datetime.now(tz=UTC)
    data = json.loads(config_file.read_text())
    today = now.date().isoformat()
    count = 0

    # Touch explicit freshness.pages
    for page in data.get("freshness", {}).get("pages", []):
        path = page.get("path", "")
        if root and not (root / path).is_file():
            continue
        page["last_reviewed"] = today
        count += 1

    # Touch inventory pages that don't have last_reviewed yet
    inv = data.get("inventory", {}).get("pages", {})
    existing = {p["path"] for p in data.get("freshness", {}).get("pages", [])}
    for path in inv:
        if path in existing:
            continue
        if root and not (root / path).is_file():
            continue
        # Skip exempt types
        if get_type_window(data, path) is None:
            continue
        # Add to freshness
        data.setdefault("freshness", {}).setdefault("pages", []).append(
            {"path": path, "last_reviewed": today}
        )
        count += 1

    config_file.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    return count


def auto_touch_on_merge(
    config_file: Path,
    changed_files: list[str],
    *,
    now: datetime | None = None,
) -> list[str]:
    """Auto-touch freshness pages that were changed in a PR. Returns touched paths."""
    now = now or datetime.now(tz=UTC)
    data = json.loads(config_file.read_text())
    pages = data.get("freshness", {}).get("pages", [])
    touched: list[str] = []

    for page in pages:
        path = page.get("path", "")
        if path in changed_files:
            page["last_reviewed"] = now.date().isoformat()
            touched.append(path)

    if touched:
        config_file.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    return touched
