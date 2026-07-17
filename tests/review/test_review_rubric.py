"""Local structural rubric for new modules — low coupling, high cohesion."""

from __future__ import annotations

from pathlib import Path

from quant.review.rubric import check_rubric


def _seed_repo(root: Path) -> None:
    (root / "src/quant/newmod").mkdir(parents=True)
    (root / "src/quant/newmod/__init__.py").write_text('"""new module."""\n')
    (root / "src/quant/newmod/core.py").write_text(
        "from quant.other.stuff import x  # coupling\n\ndef run() -> int:\n    return x\n"
    )
    (root / "docs").mkdir()
    (root / "docs/changelog.md").write_text("# Changelog\n")


def test_rubric_fails_new_package_without_design_tests_docs(tmp_path: Path) -> None:
    _seed_repo(tmp_path)
    changed = [
        "src/quant/newmod/__init__.py",
        "src/quant/newmod/core.py",
    ]
    findings = check_rubric(root=tmp_path, changed=changed)
    kinds = {f.category for f in findings}
    assert "design" in kinds
    assert "test" in kinds
    assert "docs" in kinds
    assert "changelog" in kinds
    assert "coupling" in kinds


def test_rubric_passes_when_artifacts_present(tmp_path: Path) -> None:
    _seed_repo(tmp_path)
    (tmp_path / "docs/superpowers/specs").mkdir(parents=True)
    (tmp_path / "docs/superpowers/specs/2026-07-16-newmod-design.md").write_text("# design\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_newmod_core.py").write_text("def test_ok() -> None:\n    assert True\n")
    (tmp_path / "docs/guides").mkdir()
    (tmp_path / "docs/guides/newmod.md").write_text("# newmod\n\nSee `quant.review`.\n")
    (tmp_path / "docs/changelog.md").write_text(
        "# Changelog\n\n## 2026-07-16\n\n- **newmod**([#1](https://example/pull/1)): added.\n"
    )
    # fix coupling
    (tmp_path / "src/quant/newmod/core.py").write_text("def run() -> int:\n    return 1\n")
    changed = [
        "src/quant/newmod/__init__.py",
        "src/quant/newmod/core.py",
        "docs/superpowers/specs/2026-07-16-newmod-design.md",
        "tests/test_newmod_core.py",
        "docs/guides/newmod.md",
        "docs/changelog.md",
    ]
    findings = check_rubric(root=tmp_path, changed=changed)
    assert findings == []


def test_rubric_ignores_non_new_packages(tmp_path: Path) -> None:
    (tmp_path / "src/quant/docsgov").mkdir(parents=True)
    (tmp_path / "src/quant/docsgov/refs.py").write_text("x = 1\n")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/changelog.md").write_text("# Changelog\n\n- bullet [#1](/pull/1)\n")
    changed = ["src/quant/docsgov/refs.py", "docs/changelog.md"]
    # existing package edit: only changelog gate applies if changelog missing —
    # here changelog is present, so empty.
    findings = check_rubric(root=tmp_path, changed=changed, existing_packages={"docsgov"})
    assert findings == []
