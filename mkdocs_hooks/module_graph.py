"""mkdocs hook — inject AST-generated import mermaid into module-graph.md (qs-80r).

Edges from ``quant.docsgov.module_graph`` are the SoT; the committed page keeps
AUTOGEN markers and narrative only. Not websocket realtime — refresh on every
``mkdocs build`` / docs CI.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
_URI = "architecture/module-graph.md"


def on_page_markdown(markdown: str, page: Any, config: Any, files: Any) -> str:
    del config, files  # mkdocs hook signature
    if getattr(page.file, "src_uri", None) != _URI:
        return markdown
    from quant.docsgov.module_graph import collect_edges, inject_into_markdown, render_mermaid

    edges = collect_edges(_ROOT / "src" / "quant")
    return inject_into_markdown(markdown, render_mermaid(edges))
