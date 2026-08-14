"""Scaffold the card vault directory tree from an outline yaml.

Usage (from repo root):

    uv run python learning/sdcards/scripts/scaffold_vault.py \
        learning/sdcards/outline/system-design.yaml

Creates ``vault/<domain>/<area-id>/`` for each area, plus an ``_index.md``
listing that area's topics and points so card-writing sessions (human or LLM)
can see coverage at a glance. Existing files are never overwritten; card
files are untouched.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import yaml


def _index_body(area: dict[str, Any], domain: str) -> str:
    lines = [f"# {area.get('title', area['id'])}", ""]
    if area.get("modern"):
        lines += ["> 现代补丁区 (primer 未覆盖)。", ""]
    for topic in area.get("topics", []):
        lines.append(f"## {topic['id']}")
        lines.append(f"outline: `{domain}.{area['id']}.{topic['id']}`")
        lines.append("")
        for point in topic.get("points", []):
            lines.append(f"- [ ] {point}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def scaffold(outline_path: Path) -> int:
    spec = yaml.safe_load(outline_path.read_text(encoding="utf-8"))
    domain: str = spec["domain"]
    vault = outline_path.parent.parent / "vault" / domain
    created = 0
    for area in spec.get("areas", []):
        area_dir = vault / area["id"]
        area_dir.mkdir(parents=True, exist_ok=True)
        index = area_dir / "_index.md"
        if not index.exists():
            index.write_text(_index_body(area, domain), encoding="utf-8")
            created += 1
            print(f"created {index}")
    print(f"done: {created} new _index.md under {vault}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("outline", type=Path, help="outline yaml, e.g. outline/system-design.yaml")
    args = parser.parse_args()
    if not args.outline.is_file():
        print(f"outline not found: {args.outline}", file=sys.stderr)
        return 1
    return scaffold(args.outline)


if __name__ == "__main__":
    raise SystemExit(main())
