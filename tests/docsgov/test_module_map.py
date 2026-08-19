"""qs-6yyk.27: pure-function unit coverage for quant.docsgov.module_map.

Full-repo integration (committed page == fresh render, every src module appears
exactly once) lives in tests/architecture/test_module_map_fresh.py — this file only
exercises the AST helpers in isolation with tmp_path fixtures.
"""

from __future__ import annotations

from pathlib import Path

from quant.docsgov import module_map as mm


def test_dotted_name_for_regular_module(tmp_path: Path) -> None:
    src_quant = tmp_path / "quant"
    (src_quant / "data").mkdir(parents=True)
    p = src_quant / "data" / "base.py"
    p.write_text("", encoding="utf-8")
    assert mm.dotted_name(p, src_quant) == "quant.data.base"


def test_dotted_name_for_init_is_the_package_itself(tmp_path: Path) -> None:
    src_quant = tmp_path / "quant"
    (src_quant / "data").mkdir(parents=True)
    p = src_quant / "data" / "__init__.py"
    p.write_text("", encoding="utf-8")
    assert mm.dotted_name(p, src_quant) == "quant.data"


def test_dotted_name_for_root_init_is_bare_quant(tmp_path: Path) -> None:
    src_quant = tmp_path / "quant"
    src_quant.mkdir(parents=True)
    p = src_quant / "__init__.py"
    p.write_text("", encoding="utf-8")
    assert mm.dotted_name(p, src_quant) == "quant"


def test_classify_role_precedence_entry_beats_everything() -> None:
    role = mm.classify_role(
        is_entry=True,
        top_package="core",  # would also match kernel — entry wins
        stem="commands",
        src_importers=0,
        test_importers=0,
        research_importers=0,
        has_dedicated_test=False,
        has_module_docstring=False,
    )
    assert role == "entry"


def test_classify_role_kernel_package_regardless_of_importers() -> None:
    role = mm.classify_role(
        is_entry=False,
        top_package="core",
        stem="symbols",
        src_importers=0,
        test_importers=0,
        research_importers=0,
        has_dedicated_test=False,
        has_module_docstring=False,
    )
    assert role == "kernel"


def test_classify_role_private_name_wins_over_wired() -> None:
    role = mm.classify_role(
        is_entry=False,
        top_package="strategy",
        stem="_tradable_seal",
        src_importers=3,  # would be "wired" if not for the leading underscore
        test_importers=0,
        research_importers=0,
        has_dedicated_test=False,
        has_module_docstring=True,
    )
    assert role == "private"


def test_classify_role_dunder_init_is_not_private() -> None:
    role = mm.classify_role(
        is_entry=False,
        top_package="alpha",
        stem="__init__",
        src_importers=0,
        test_importers=1,
        research_importers=0,
        has_dedicated_test=False,
        has_module_docstring=False,
    )
    assert role == "test-only"


def test_classify_role_wired_needs_cross_package_importer() -> None:
    role = mm.classify_role(
        is_entry=False,
        top_package="data",
        stem="yahoo",
        src_importers=1,
        test_importers=5,
        research_importers=0,
        has_dedicated_test=False,
        has_module_docstring=False,
    )
    assert role == "wired"


def test_classify_role_tool_from_dedicated_test_file_alone() -> None:
    role = mm.classify_role(
        is_entry=False,
        top_package="scout",
        stem="video",
        src_importers=0,
        test_importers=0,
        research_importers=0,
        has_dedicated_test=True,
        has_module_docstring=False,
    )
    assert role == "tool"


def test_classify_role_tool_from_docstring_alone() -> None:
    role = mm.classify_role(
        is_entry=False,
        top_package="sit",
        stem="loss",
        src_importers=0,
        test_importers=0,
        research_importers=0,
        has_dedicated_test=False,
        has_module_docstring=True,
    )
    assert role == "tool"


def test_classify_role_test_only_needs_no_docstring_and_no_dedicated_test() -> None:
    role = mm.classify_role(
        is_entry=False,
        top_package="alpha",
        stem="__init__",
        src_importers=0,
        test_importers=1,
        research_importers=0,
        has_dedicated_test=False,
        has_module_docstring=False,
    )
    assert role == "test-only"


def test_classify_role_research_support() -> None:
    role = mm.classify_role(
        is_entry=False,
        top_package="alpha",
        stem="crossmodal",
        src_importers=0,
        test_importers=0,
        research_importers=2,
        has_dedicated_test=False,
        has_module_docstring=False,
    )
    assert role == "research-support"


def test_classify_role_fallback_when_nothing_imports_it_anywhere() -> None:
    """The exact case the ticket exists to protect: 0 importers, no docstring — still `tool`."""
    role = mm.classify_role(
        is_entry=False,
        top_package="scout",
        stem="adhoc_thing",
        src_importers=0,
        test_importers=0,
        research_importers=0,
        has_dedicated_test=False,
        has_module_docstring=False,
    )
    assert role == "tool"


def test_summary_prefers_module_docstring_over_def_docstring() -> None:
    import ast

    tree = ast.parse('"""Module-level summary."""\n\ndef f():\n    """Def summary."""\n')
    summary, is_module_doc = mm._summary(tree)
    assert summary == "Module-level summary."
    assert is_module_doc is True


def test_summary_falls_back_to_first_def_docstring() -> None:
    import ast

    tree = ast.parse('def f():\n    """Def summary."""\n')
    summary, is_module_doc = mm._summary(tree)
    assert summary == "Def summary."
    assert is_module_doc is False


def test_summary_dash_when_nothing_documented() -> None:
    import ast

    tree = ast.parse("x = 1\n")
    summary, is_module_doc = mm._summary(tree)
    assert summary == "—"
    assert is_module_doc is False


def test_summary_escapes_pipes_and_truncates_long_lines() -> None:
    import ast

    long_line = "a" * 200
    tree = ast.parse(f'"""{long_line} | with a pipe."""\n')
    summary, _ = mm._summary(tree)
    assert "|" not in summary or "\\|" in summary
    assert len(summary) <= 141


def test_public_count_uses_dunder_all_when_present() -> None:
    import ast

    tree = ast.parse('__all__ = ["a", "b"]\n\ndef a():\n    pass\n\ndef _private():\n    pass\n')
    assert mm._public_count(tree) == 2


def test_public_count_falls_back_to_top_level_names() -> None:
    import ast

    tree = ast.parse("def a():\n    pass\n\ndef _b():\n    pass\n\nclass C:\n    pass\n")
    assert mm._public_count(tree) == 2


def test_inject_into_markdown_replaces_between_markers() -> None:
    page = f"# head\n\n{mm.MARKER_BEGIN}\nOLD\n{mm.MARKER_END}\n\ntail\n"
    out = mm.inject_into_markdown(page, "NEW TABLE\n")
    assert "OLD" not in out
    assert "NEW TABLE" in out
    assert out.startswith("# head\n\n" + mm.MARKER_BEGIN)
    assert out.endswith("tail\n")


def test_inject_into_markdown_raises_without_markers() -> None:
    import pytest

    with pytest.raises(ValueError, match="AUTOGEN:MODULE_MAP"):
        mm.inject_into_markdown("# no markers here\n", "TABLE\n")


def test_cli_command_modules_reads_fully_qualified_literals(tmp_path: Path) -> None:
    cli_py = tmp_path / "cli.py"
    cli_py.write_text(
        'COMMAND_MODULES: tuple[str, ...] = (\n    "quant.backtest.commands",\n    "quant.data.commands",\n)\n',
        encoding="utf-8",
    )
    assert mm._cli_command_modules(cli_py) == ("quant.backtest.commands", "quant.data.commands")


def test_web_router_modules_maps_include_router_calls(tmp_path: Path) -> None:
    app_py = tmp_path / "app.py"
    app_py.write_text(
        "from quant.web.routers import desk, market\n\n"
        "def build():\n"
        '    app.include_router(desk.router, prefix="/api/reports")\n'
        '    app.include_router(market.router, prefix="/api/data")\n',
        encoding="utf-8",
    )
    repo_root = tmp_path
    (repo_root / "src/quant/web").mkdir(parents=True)
    (repo_root / "src/quant/web/app.py").write_text(app_py.read_text(encoding="utf-8"))
    result = mm._web_router_modules(repo_root)
    assert (
        result["quant.web.routers.desk"]
        == "FastAPI router included in `web/app.py`(`/api/reports`)"
    )
    assert (
        result["quant.web.routers.market"] == "FastAPI router included in `web/app.py`(`/api/data`)"
    )
