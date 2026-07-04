"""Spec for project-root resolution — in-repo vs pip-installed (Streamlit Cloud).

In a source checkout, ``src/quant/config.py`` sits two parents below the repo root, so
``parents[2]`` is right. When the package is *pip-installed* (e.g. Streamlit Community Cloud
installs ``.[app]`` into a venv), ``parents[2]`` lands in ``site-packages/../..`` — a directory
with no ``market_data/`` — and every committed-data path breaks. The resolver must detect the
installed case (no repo markers next to the package) and fall back to the process cwd, which on
Streamlit Cloud is the mounted repo checkout.
"""

from __future__ import annotations

from pathlib import Path

from quant.config import PROJECT_ROOT, _resolve_project_root


def test_in_repo_layout_uses_file_derived_root(tmp_path: Path) -> None:
    # simulate a source checkout: <root>/pyproject.toml + <root>/src/quant/config.py
    root = tmp_path / "repo"
    pkg_file = root / "src" / "quant" / "config.py"
    pkg_file.parent.mkdir(parents=True)
    pkg_file.touch()
    (root / "pyproject.toml").touch()
    assert _resolve_project_root(pkg_file, cwd=tmp_path / "elsewhere") == root


def test_installed_layout_falls_back_to_cwd(tmp_path: Path) -> None:
    # simulate pip install: <venv>/lib/python3.11/site-packages/quant/config.py — no repo
    # markers at parents[2] (= lib/python3.11) -> fall back to the process cwd.
    pkg_file = tmp_path / "venv" / "lib" / "python3.11" / "site-packages" / "quant" / "config.py"
    pkg_file.parent.mkdir(parents=True)
    pkg_file.touch()
    workdir = tmp_path / "mounted-repo"
    workdir.mkdir()
    assert _resolve_project_root(pkg_file, cwd=workdir) == workdir


def test_market_data_marker_also_counts(tmp_path: Path) -> None:
    # a checkout identified by market_data/ alone (e.g. a sparse copy) still resolves in-repo.
    root = tmp_path / "repo2"
    pkg_file = root / "src" / "quant" / "config.py"
    pkg_file.parent.mkdir(parents=True)
    pkg_file.touch()
    (root / "market_data").mkdir()
    assert _resolve_project_root(pkg_file, cwd=tmp_path) == root


def test_current_project_root_still_the_repo() -> None:
    # in this source checkout the resolved root carries the repo markers (unchanged behavior).
    assert (PROJECT_ROOT / "pyproject.toml").is_file()
    assert (PROJECT_ROOT / "market_data").is_dir()
