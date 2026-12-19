"""docsgov.ideas — the "every ledger family gets an ideas page" hard gate.

for-agents.md declares the ideas page a hard deliverable; this makes it a mechanism: a
family present in the ledger but absent from the mapping FAILS CI. Existing debt is
grandfathered explicitly (mapped to null) so the gate only enforces on new work
while keeping the debt visible.
"""

from __future__ import annotations

from pathlib import Path

from quant.docsgov.ideas import check_ideas


def _repo(tmp_path: Path) -> Path:
    (tmp_path / "docs/ideas").mkdir(parents=True)
    (tmp_path / "docs/ideas/high52w.md").write_text("# 52 周高点\n")
    (tmp_path / "docs/ideas/index.md").write_text("| 思路 |\n|---|\n| [52w](high52w.md) |\n")
    (tmp_path / "mkdocs.yml").write_text("nav:\n  - 思路:\n      - x: ideas/high52w.md\n")
    return tmp_path


def _cfg(mapping: dict) -> dict:
    return {"ideas": {"pages": mapping}}


class TestIdeasGate:
    def test_mapped_and_wired_family_passes(self, tmp_path: Path) -> None:
        root = _repo(tmp_path)
        cfg = _cfg({"high52w": "docs/ideas/high52w.md"})
        assert check_ideas(root, cfg, families={"high52w"}) == []

    def test_unmapped_new_family_fails_with_instructions(self, tmp_path: Path) -> None:
        root = _repo(tmp_path)
        cfg = _cfg({"high52w": "docs/ideas/high52w.md"})
        findings = check_ideas(root, cfg, families={"high52w", "shiny_new"})
        assert len(findings) == 1
        f = findings[0]
        assert f.target == "shiny_new"
        assert "_template.md" in f.detail  # tells the agent exactly what to do

    def test_grandfathered_family_passes_but_is_reportable(self, tmp_path: Path) -> None:
        root = _repo(tmp_path)
        cfg = _cfg({"high52w": "docs/ideas/high52w.md", "old_debt": None})
        assert check_ideas(root, cfg, families={"old_debt"}) == []

    def test_mapped_page_must_exist_and_be_in_nav_and_index(self, tmp_path: Path) -> None:
        root = _repo(tmp_path)
        cfg = _cfg({"ghost": "docs/ideas/ghost.md"})
        findings = check_ideas(root, cfg, families={"ghost"})
        assert [f.detail for f in findings] and "does not exist" in findings[0].detail
        # page exists but not wired into nav / index
        (root / "docs/ideas/lonely.md").write_text("# lonely\n")
        cfg = _cfg({"fam2": "docs/ideas/lonely.md"})
        details = " | ".join(f.detail for f in check_ideas(root, cfg, families={"fam2"}))
        assert "mkdocs.yml nav" in details and "ideas/index.md" in details
