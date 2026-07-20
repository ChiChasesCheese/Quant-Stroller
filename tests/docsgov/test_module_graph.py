"""qs-80r: AST import graph → mermaid; generated edges are SoT for module-graph.md."""

from __future__ import annotations

from pathlib import Path

import pytest

from quant.docsgov import module_graph as mg

REPO = Path(__file__).resolve().parents[2]
SRC_QUANT = REPO / "src" / "quant"
MODULE_GRAPH_MD = REPO / "docs" / "architecture" / "module-graph.md"


def test_collect_edges_from_tiny_tree(tmp_path: Path) -> None:
    root = tmp_path / "quant"
    (root / "data").mkdir(parents=True)
    (root / "core").mkdir()
    (root / "data" / "__init__.py").write_text("from quant.core import Symbol\n", encoding="utf-8")
    (root / "core" / "__init__.py").write_text("", encoding="utf-8")
    (root / "config.py").write_text("from quant.core import Symbol\n", encoding="utf-8")

    edges = mg.collect_edges(root)
    assert ("data", "core") in edges
    assert ("config", "core") in edges
    assert ("data", "data") not in edges


def test_collect_edges_resolves_relative_imports(tmp_path: Path) -> None:
    root = tmp_path / "quant"
    (root / "strategy").mkdir(parents=True)
    (root / "backtest").mkdir()
    (root / "strategy" / "__init__.py").write_text("", encoding="utf-8")
    (root / "backtest" / "__init__.py").write_text("", encoding="utf-8")
    (root / "strategy" / "adapter.py").write_text(
        "from ..backtest.engine import SignalFn\n", encoding="utf-8"
    )
    (root / "backtest" / "exit_backtest.py").write_text(
        "from ..strategy.exit import ExitPolicy\n", encoding="utf-8"
    )

    edges = mg.collect_edges(root)
    assert ("strategy", "backtest") in edges
    assert ("backtest", "strategy") in edges


def test_render_mermaid_is_deterministic_and_lists_edges() -> None:
    edges = frozenset({("experiment", "data"), ("data", "config"), ("strategy", "backtest")})
    a = mg.render_mermaid(edges)
    b = mg.render_mermaid(edges)
    assert a == b
    assert "```mermaid" in a
    assert "experiment --> data" in a
    assert "data --> config" in a
    assert "strategy --> backtest" in a


def test_inject_replaces_between_markers() -> None:
    md = f"# title\n\n{mg.MARKER_BEGIN}\nOLD\n{mg.MARKER_END}\n\ntail\n"
    out = mg.inject_into_markdown(md, "```mermaid\nflowchart TB\n    a --> b\n```\n")
    assert "OLD" not in out
    assert "a --> b" in out
    assert mg.MARKER_BEGIN in out
    assert mg.MARKER_END in out
    assert out.endswith("tail\n")


def test_inject_raises_when_markers_missing() -> None:
    with pytest.raises(ValueError, match="AUTOGEN:MODULE_GRAPH"):
        mg.inject_into_markdown("# no markers\n", "x")


def test_real_src_quant_edges_include_known_couplings() -> None:
    """Drift guard: live tree must still expose the documented core cycles/edges."""
    edges = mg.collect_edges(SRC_QUANT)
    assert ("strategy", "backtest") in edges
    assert ("backtest", "strategy") in edges
    assert ("experiment", "data") in edges
    assert ("data", "config") in edges
    assert ("web", "reports") in edges


def test_module_graph_md_has_autogen_markers_not_hand_edges() -> None:
    text = MODULE_GRAPH_MD.read_text(encoding="utf-8")
    assert mg.MARKER_BEGIN in text
    assert mg.MARKER_END in text
    begin = text.index(mg.MARKER_BEGIN) + len(mg.MARKER_BEGIN)
    end = text.index(mg.MARKER_END)
    between = text[begin:end]
    # Source page keeps a placeholder only — edges come from build-time inject.
    # (HTML comment closers contain "-->"; look for mermaid edge syntax instead.)
    assert not any(
        line.strip() and not line.strip().startswith("<!--") and "-->" in line
        for line in between.splitlines()
    )
    assert "生成边" in text or "SoT" in text or "事实来源" in text
    assert "LLM" in text or "DeepWiki" in text


def test_build_page_contains_all_collected_edges() -> None:
    """Simulated mkdocs inject: every AST edge must appear in the page mermaid."""
    edges = mg.collect_edges(SRC_QUANT)
    mermaid = mg.render_mermaid(edges)
    page = mg.inject_into_markdown(
        MODULE_GRAPH_MD.read_text(encoding="utf-8"),
        mermaid,
    )
    for src, dst in sorted(edges):
        assert f"{src} --> {dst}" in page, f"missing edge {src} → {dst}"
