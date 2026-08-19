"""Family alias registry — one research direction, one canonical name.

Shared by ``xref`` (integrity gate) and ``ledger.scoreboard`` / ``family_history``
(aggregation). Config SOT: ``config/family_aliases.json``. Does not rewrite ledger
parquet rows; callers map at read time.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

DEFAULT_ALIAS_CONFIG = Path(__file__).resolve().parents[3] / "config" / "family_aliases.json"


@dataclass(frozen=True)
class AliasGroup:
    """One canonical family name and its registered aliases (excluding the canonical)."""

    canonical: str
    aliases: frozenset[str]


def load_alias_groups(path: Path | None = None) -> tuple[AliasGroup, ...]:
    """Load alias groups from JSON. Missing/empty file → empty tuple."""
    cfg = path or DEFAULT_ALIAS_CONFIG
    return _load_alias_groups_cached(str(cfg.resolve()) if cfg.exists() else "")


def alias_to_canonical_map(path: Path | None = None) -> dict[str, str]:
    """Map every known name (canonical + aliases) → canonical."""
    out: dict[str, str] = {}
    for group in load_alias_groups(path):
        out[group.canonical] = group.canonical
        for alias in group.aliases:
            out[alias] = group.canonical
    return out


def canonical_family(name: str, *, path: Path | None = None) -> str:
    """Return the canonical family for ``name``; unknown names pass through unchanged."""
    text = str(name).strip()
    if not text:
        return text
    return alias_to_canonical_map(path).get(text, text)


def names_for_family(name: str, *, path: Path | None = None) -> frozenset[str]:
    """All registered spellings of the same research direction (incl. ``name``)."""
    text = str(name).strip()
    if not text:
        return frozenset()
    mapping = alias_to_canonical_map(path)
    canon = mapping.get(text, text)
    members = {k for k, v in mapping.items() if v == canon}
    members.add(text)
    members.add(canon)
    return frozenset(members)


def registered_alias_pairs(path: Path | None = None) -> set[frozenset[str]]:
    """Pairs ``{canonical, alias}`` for xref integrity checks."""
    pairs: set[frozenset[str]] = set()
    for group in load_alias_groups(path):
        for alias in group.aliases:
            pairs.add(frozenset((group.canonical, alias)))
    return pairs


@lru_cache(maxsize=8)
def _load_alias_groups_cached(resolved: str) -> tuple[AliasGroup, ...]:
    if not resolved:
        return ()
    path = Path(resolved)
    if not path.is_file():
        return ()
    raw = json.loads(path.read_text(encoding="utf-8"))
    groups: list[AliasGroup] = []
    for item in raw.get("alias_groups", []):
        if not isinstance(item, dict):
            continue
        canonical = _string_value(item.get("canonical"))
        if not canonical:
            continue
        aliases = frozenset(
            a
            for a in (_string_value(v) for v in _as_list(item.get("aliases")))
            if a and a != canonical
        )
        groups.append(AliasGroup(canonical=canonical, aliases=aliases))
    return tuple(groups)


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _string_value(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value != value:  # NaN
        return ""
    text = str(value).strip()
    return "" if text in {"", "nan", "<NA>"} else text
