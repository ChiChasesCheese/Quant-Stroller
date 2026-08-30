"""qs-6yyk.27: committed docs/architecture/module-map.md AUTOGEN block is the AST SoT.

Mirrors tests/docsgov/test_module_graph.py's drift discipline: the committed page is
not allowed to diverge from what `quant.docsgov.module_map.render_markdown` produces
right now. `python -m quant.docsgov module-map` runs exactly this comparison in CI /
pre-push (via `docsgov all`) — this test is the same check, addressable directly.
"""

from __future__ import annotations

from pathlib import Path

from quant.docsgov import module_map as mm

REPO = Path(__file__).resolve().parents[2]
SRC_QUANT = REPO / "src" / "quant"
MODULE_MAP_MD = REPO / "docs" / "architecture" / "module-map.md"


def test_committed_module_map_matches_fresh_render() -> None:
    text = MODULE_MAP_MD.read_text(encoding="utf-8")
    committed = text.split(mm.MARKER_BEGIN, 1)[1].split(mm.MARKER_END, 1)[0].strip("\n")
    fresh = mm.render_markdown(REPO).strip("\n")
    assert committed == fresh, (
        "docs/architecture/module-map.md is stale — regenerate with "
        "`uv run python -m quant.docsgov module-map --write` and commit the result"
    )


def test_check_module_map_is_clean_against_the_committed_page() -> None:
    assert mm.check_module_map(REPO) == []


def test_every_src_module_appears_exactly_once() -> None:
    modules = mm.collect_modules(REPO)
    dotted_names = [m.dotted for m in modules]
    assert len(dotted_names) == len(set(dotted_names)), "duplicate dotted module name in the map"

    expected = {mm.dotted_name(p, SRC_QUANT) for p in SRC_QUANT.rglob("*.py")}
    assert set(dotted_names) == expected


def test_role_is_always_one_of_the_documented_tags() -> None:
    valid_roles = {"entry", "kernel", "wired", "tool", "research-support", "test-only", "private"}
    for m in mm.collect_modules(REPO):
        assert m.role in valid_roles, f"{m.dotted} has undocumented role {m.role!r}"
