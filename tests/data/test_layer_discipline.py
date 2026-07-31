"""Layer discipline, enforced by the suite (not by convention or reviewer memory).

The data-stage contract (raw/bars/panel) (src/quant/data/DATA_SOURCES_REPORT.html §4): raw zones
(fornax ``~/dataset`` jqdata, ``data_lake/raw`` EODHD) are the data layer's private
business. Strategy / backtest / research code reads panels (or bars via ``load_bars``);
it never opens vendor-verbatim files directly. Bypassing the layer is how the CN
row-pick bug family happened (inline ``_fundamental_panel`` reimplementations poisoned
four scripts' verdicts — see docs/research-log.md), so this is a correctness gate, not
style.

Mechanics: AST scan for raw-path markers in *code* string constants (docstrings and
comments are prose, not access — they don't trip) plus ``quant.data.sources`` imports
outside the data layer. Legacy violators are pinned in an explicit allowlist that may
only shrink: those scripts' verdicts are already delivered and their bytes stay stable
for reproducibility; new code gets no such pass.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

RAW_MARKERS = ("CN_DATASET", "~/dataset", "data_lake", "raw/eodhd", "raw/openbb")

# Verdict-delivered scripts kept byte-stable; the row-pick lesson is theirs already.
# Shrink-only: rewriting them onto cn_ashare panels closes the entry.
LEGACY_RAW_READERS = {
    "research/alpha_zoo_e2e.py",
    "research/cn_ashare_smoke_e2e.py",
    "research/cn_factors_e2e.py",
    "research/cn_pead_strategy_e2e.py",
    "research/multi_asset_book_e2e.py",
    "research/multi_asset_combo_e2e.py",
}
# raw->panel pipeline tooling (read-only gather+clean over ~/dataset, writes the cleaned
# cache other scripts consume). It IS the layer boundary, research/ is just its home.
DATA_LAYER_TOOLS = {
    "research/fornax_data_prep.py",
    # cross-source reconciliation drivers: their whole job is to compare RAW vendor feeds
    # against an independent source. Reading through the panel layer would hide exactly the
    # vendor bugs they exist to find (segment rows masquerading as totals, phantom splits).
    "research/xsource_fundamentals_reconcile.py",
    # NVDA adj-divergence diagnosis (qs-thq): companion to xsource_us_eod_reconcile.py — only
    # probes for ~/workspace/zc/data_lake's *presence* (never reads its contents) to report an
    # honest FORNAX_E2E=BLOCKED/OK, and its --live path fetches the same raw EODHD/Yahoo/FMP
    # vendor feeds that driver does. Same class, same reason for the exemption.
    "research/diagnose_nvda_adj.py",
    # fornax archive inventory (2026-07-31): its entire job is to MEASURE the raw archive —
    # span and schema per layer — so reading through a panel would answer a different
    # question. Deliberately dependency-free so it can be piped over ssh to a borrowed host
    # without deploying a branch; it is read-only and writes nothing under ~/dataset.
    "research/jqdata_inventory_probe.py",
}

# Intraday research has no panel layer to read through — ohlcv_panels is daily-only — so these
# legitimately open the raw zone. Entries leave this set when an intraday panel builder exists.
INTRADAY_RAW_READERS = {"research/expiry_day_intraday_e2e.py"}

# The ingest CLI command is the data layer's user interface; sources import is its job.
SOURCES_IMPORT_EXEMPT = {"src/quant/cli.py"}


def _code_strings(tree: ast.AST) -> Iterator[tuple[int, str]]:
    """Yield (lineno, value) for string constants that are code, not docstrings."""
    docstrings: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            body = node.body
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                docstrings.add(id(body[0].value))
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in docstrings
        ):
            yield node.lineno, node.value


def _l0_hits(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [
        f"{path.relative_to(REPO)}:{lineno}: {value!r}"
        for lineno, value in _code_strings(tree)
        for marker in RAW_MARKERS
        if marker in value
    ]


def _scan(root: Path, *, skip: set[str] = frozenset()) -> list[str]:  # type: ignore[assignment]
    hits: list[str] = []
    for path in sorted(root.rglob("*.py")):
        if str(path.relative_to(REPO)) in skip:
            continue
        hits.extend(_l0_hits(path))
    return hits


def test_src_quant_outside_data_layer_never_touches_l0() -> None:
    hits = [
        h
        for h in _scan(REPO / "src" / "quant")
        if not h.startswith("src/quant/data/")  # the data layer itself owns raw
    ]
    assert not hits, "raw paths leaked outside the data layer:\n" + "\n".join(hits)


def test_research_reads_l2_not_l0() -> None:
    hits = _scan(
        REPO / "research", skip=LEGACY_RAW_READERS | DATA_LAYER_TOOLS | INTRADAY_RAW_READERS
    )
    assert not hits, (
        "research scripts must read L2 panels (cn_ashare.cn_panel / UniversePanel / "
        "load_bars), never raw vendor files. New L0 access:\n" + "\n".join(hits)
    )


def test_legacy_allowlist_only_shrinks() -> None:
    gone = [rel for rel in LEGACY_RAW_READERS | DATA_LAYER_TOOLS if not (REPO / rel).exists()]
    assert not gone, f"remove deleted files from the allowlist: {gone}"
    # Every allowlisted file must still actually hit a marker — otherwise it has been
    # cleaned up and its pass should be revoked here.
    stale = [rel for rel in sorted(LEGACY_RAW_READERS) if not _l0_hits(REPO / rel)]
    assert not stale, f"these no longer touch L0 — shrink the allowlist: {stale}"


def test_only_data_layer_imports_sources() -> None:
    offenders: list[str] = []
    for path in sorted((REPO / "src" / "quant").rglob("*.py")):
        rel = str(path.relative_to(REPO))
        if rel.startswith("src/quant/data/") or rel in SOURCES_IMPORT_EXEMPT:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith(
                "quant.data.sources"
            ):
                offenders.append(f"{rel}:{node.lineno}")
            if isinstance(node, ast.Import) and any(
                alias.name.startswith("quant.data.sources") for alias in node.names
            ):
                offenders.append(f"{rel}:{node.lineno}")
    assert not offenders, (
        "vendor source adapters are data-layer internals; upper layers go through "
        "load_bars / panels:\n" + "\n".join(offenders)
    )
