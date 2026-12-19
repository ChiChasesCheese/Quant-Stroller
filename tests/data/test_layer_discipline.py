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

A string-constant scan has one obvious bypass, and twelve pods found it: ``"CN_" +
"DATASET"`` splits the marker across two constants so neither one matches. Sixteen sites
split an env key that way; **fourteen** of them reassembled an actual marker (``CN_DATASET``)
and so actually dodged this gate — podH's and podK's ``"FORNAX_" + "DATASET"`` never could,
because ``FORNAX_DATASET`` is not in ``RAW_MARKERS`` (qs-e1nu.7). All sixteen now call
:mod:`quant.data.cn_ashare` accessors — the raw zone's one honest door — and
``test_no_split_marker_evasion`` below folds any parse-time-decidable assembly (``+`` chains of
any depth, ``join`` / ``format`` / f-strings / ``Path(a) / b`` / literal-bound names) before
matching, so re-inventing the trick with one more ``+`` does not work either. What it cannot
see is stated in that function's docstring, and it is not "nothing".
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

RAW_MARKERS = ("CN_DATASET", "~/dataset", "data_lake", "raw/eodhd", "raw/openbb", "raw/ib")

# Verdict-delivered scripts kept byte-stable; the row-pick lesson is theirs already.
# Shrink-only: rewriting them onto cn_ashare panels closes the entry.
#
# EMPTY as of qs-e1nu.7. The six that lived here (alpha_zoo / cn_ashare_smoke / cn_factors /
# cn_pead_strategy / multi_asset_book / multi_asset_combo e2e) each had exactly ONE marker — the
# archive-root expression — and now call ``cn_root()`` / ``cn_archive_root()``, which resolve to the
# same directory, so no verdict moved. Nothing may be added back: a new violator is a bug in the
# data layer's surface, and the fix is an accessor, not an entry here.
LEGACY_RAW_READERS: set[str] = set()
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


def _code_string_nodes(tree: ast.AST) -> Iterator[ast.Constant]:
    """Yield the string constants that are code, not docstrings."""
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
            yield node


def _code_strings(tree: ast.AST) -> Iterator[tuple[int, str]]:
    """(lineno, value) for the same nodes — kept for readers that only want the text."""
    for node in _code_string_nodes(tree):
        yield node.lineno, str(node.value)


# Calls whose arguments are DISPLAY, not access: the string is being *talked about*, not opened.
# Deliberately short and boring. Every name here provably cannot read a file, so adding one can
# only ever excuse prose; a path sink must never appear in this set.
_DISPLAY_SINKS: frozenset[str] = frozenset(
    {
        "print",
        "click.echo",
        "click.secho",
        "warnings.warn",
        "pytest.fail",
        "sys.stderr.write",
        "sys.stdout.write",
        *(
            f"{recv}.{level}"
            for recv in ("log", "logger", "logging", "LOG", "LOGGER", "self.log", "_log")
            for level in ("debug", "info", "warning", "warn", "error", "exception", "critical")
        ),
    }
)


def _display_only_strings(tree: ast.AST) -> set[int]:
    """``id()`` of every string constant that appears ONLY as a display-call argument.

    **The criterion is behavioural, not lexical** (qs-e1nu.28). ``_l0_hits`` used to hit on
    ``marker in value`` for any code string, so a diagnostic ``print(f"... ~/dataset ...")`` and a
    ``pd.read_parquet("~/dataset/...")`` were judged the same thing — which is how one truthful
    sentence about a FRED probe turned main red (``research/bond_cm_benchmark_recon.py:243``,
    reworded by hotfix #656). Data access is ``open()`` / ``read_parquet()`` / ``Path``
    composition; a substring inside a sentence is not.

    ``_code_string_nodes`` already admits this distinction — it exempts docstrings, i.e. the gate
    already concedes that *prose about data* is not *code that reads data*. This extends the same
    line past docstrings instead of drawing it only there.

    **Why the exemption is negative rather than positive.** The obvious shape is "hit only when
    the string reaches a path sink". That inverts the default to *pass*, so every access route the
    scan does not model — a helper taking a path parameter, a module constant consumed three files
    away, a runtime join — silently stops being reported and the gate quietly weakens without
    anybody editing it. Here the default stays **hit**: only strings whose sole appearance is a
    display argument are excused. A marker string that shows up anywhere else at all — assigned to
    a name, joined, handed to an unmodelled callee — still hits.

    **Nested calls do not launder anything.** Collection refuses to descend into a non-display
    ``Call`` inside a display argument, so ``print(open("~/dataset/x").read())`` keeps its hit: the
    literal is an argument to ``open``, and wrapping ``open`` in a ``print`` must not excuse it.

    **Why not an allowlist.** ``test_legacy_allowlist_only_shrinks`` requires every allowlisted
    file to STILL hit a marker or lose its pass. A file that merely *mentions* a raw path would hit
    forever, so its entry could never shrink — a permanent tenant in a shrink-only ratchet, which
    both dilutes the allowlist and disables the ratchet for that row. #656 was right to reword
    rather than allowlist; this is what makes rewording unnecessary next time.
    """

    def display_args(call: ast.Call) -> Iterator[ast.Constant]:
        """String constants in this call's arguments, NOT descending into nested calls."""

        def walk(node: ast.AST) -> Iterator[ast.Constant]:
            if isinstance(node, ast.Call):
                return  # an inner call consumes the value; that consumer decides, not us
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                yield node
            for child in ast.iter_child_nodes(node):
                yield from walk(child)

        for arg in [*call.args, *(kw.value for kw in call.keywords)]:
            yield from walk(arg)

    displayed: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _dotted(node.func) in _DISPLAY_SINKS:
            displayed.update(id(c) for c in display_args(node))
    return displayed


def _l0_hits(path: Path) -> list[str]:
    return _l0_hits_in(path.read_text(encoding="utf-8"), str(path.relative_to(REPO)))


def _l0_hits_in(source: str, label: str) -> list[str]:
    """Same scan over source text — so the criterion has positive/negative controls of its own,
    the way ``_split_marker_evasions_in`` does. A gate whose judgement is only ever exercised
    against the live tree cannot be shown to still catch anything once it is narrowed."""
    tree = ast.parse(source)
    excused = _display_only_strings(tree)
    return [
        f"{label}:{node.lineno}: {node.value!r}"
        for node in _code_string_nodes(tree)
        if id(node) not in excused
        for marker in RAW_MARKERS
        if marker in str(node.value)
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
        "research scripts must read L2 panels (cn_ashare.cn_panel / panel.ohlcv_panels / "
        "load_bars), never raw vendor files. New L0 access:\n" + "\n".join(hits)
    )


def test_legacy_allowlist_only_shrinks() -> None:
    gone = [rel for rel in LEGACY_RAW_READERS | DATA_LAYER_TOOLS if not (REPO / rel).exists()]
    assert not gone, f"remove deleted files from the allowlist: {gone}"
    # Every allowlisted file must still actually hit a marker — otherwise it has been
    # cleaned up and its pass should be revoked here.
    stale = [rel for rel in sorted(LEGACY_RAW_READERS) if not _l0_hits(REPO / rel)]
    assert not stale, f"these no longer touch L0 — shrink the allowlist: {stale}"


# The two halves of qs-e1nu.28's bargain, as executable cases. A gate narrowed without both is
# indistinguishable from a gate broken: one side proves it still catches a real read, the other
# proves it stopped biting the sentence that merely names a path.
REAL_RAW_READS: dict[str, str] = {
    "read_parquet literal": 'import pandas as pd\ndf = pd.read_parquet("~/dataset/cn_stock/x.parquet")\n',
    "open literal": 'fh = open("~/dataset/cn_stock/x.csv")\n',
    "Path composition": 'from pathlib import Path\np = Path("~/dataset") / "cn_stock"\n',
    "module constant": 'RAW_ROOT = "~/dataset/cn_stock"\n',
    "unmodelled callee": 'load_everything("data_lake/raw/eodhd")\n',
    "write side": 'df.to_parquet("data_lake/raw/eodhd/out.parquet")\n',
    # the laundering attempt: wrapping a real read in a display call must not excuse it
    "read nested in print": 'print(open("~/dataset/cn_stock/x.csv").read())\n',
    "read nested in an f-string": "print(f\"{open('~/dataset/x').read()}\")\n",
}

DIAGNOSTIC_PROSE: dict[str, str] = {
    # the exact shape that turned main red: research/bond_cm_benchmark_recon.py:243 (hotfix #656)
    "print states a finding": 'print("fornax ~/dataset = no fixed income series")\n',
    "f-string narrative": 'n = 3\nprint(f"probed {n} series under ~/dataset — none usable")\n',
    "click.echo": 'import click\nclick.echo("expected data_lake/raw/eodhd, found nothing")\n',
    "logger": 'logger.warning("~/dataset not mounted on this host")\n',
    "warnings.warn": 'import warnings\nwarnings.warn("raw/eodhd is fornax-only")\n',
}


def test_the_l0_scan_still_catches_every_real_raw_read() -> None:
    """Positive control: narrowing the criterion must not cost a single true positive.

    Without this, "the gate stopped false-alarming" and "the gate stopped working" look the same.
    """
    missed = [name for name, src in REAL_RAW_READS.items() if not _l0_hits_in(src, name)]

    assert not missed, f"the layer gate no longer sees a real raw read — missed: {missed}"


def test_the_l0_scan_leaves_diagnostic_prose_alone() -> None:
    """Negative control: a string that is merely *displayed* is not data access (qs-e1nu.28).

    Data access is open()/read_parquet()/Path composition. A path substring inside a sentence a
    script prints is a fact about the world, honestly reported — and #654 was forced to reword one
    to get main green again.
    """
    noisy = {name: _l0_hits_in(src, name) for name, src in DIAGNOSTIC_PROSE.items()}
    noisy = {k: v for k, v in noisy.items() if v}

    assert not noisy, f"the layer gate is still reading prose as access: {noisy}"


def test_a_marker_string_used_for_both_still_hits() -> None:
    """The default stays HIT: appearing in a display call does not launder a name that is also
    used as a path. Only strings whose SOLE appearance is display are excused."""
    src = 'ROOT = "~/dataset/cn_stock"\nprint(ROOT)\nopen(ROOT)\n'

    assert _l0_hits_in(src, "both")


def test_the_docstring_exemption_is_unchanged_positive_control() -> None:
    """The line this criterion extends was already drawn at docstrings — pin that it is still
    there, so "prose does not hit" cannot silently become "nothing hits"."""
    assert not _l0_hits_in('"""We read ~/dataset on fornax."""\n', "doc")
    assert _l0_hits_in('x = "~/dataset"\n', "code")


def _dotted(node: ast.AST) -> str:
    """``os.path.sep`` -> ``"os.path.sep"``; anything else -> ``""``."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return ""
    parts.append(node.id)
    return ".".join(reversed(parts))


def _fold_int(node: ast.AST) -> int | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, int):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        inner = _fold_int(node.operand)
        return None if inner is None else -inner
    return None


def _fold_str(node: ast.AST, env: dict[str, str]) -> str | None:
    """The value of ``node`` if it is decidable at parse time, else ``None``.

    Folds the ways a string can be assembled from literals: ``+`` chains of any depth, f-strings,
    ``join`` / ``format`` / ``%``, ``Path(a) / b``, ``os.path.join``, ``os.sep``, ``bytes.decode``,
    slicing, ``chr``, and names bound once to a foldable literal. ``None`` the moment a leaf is
    runtime-valued — a genuine ``prefix + code`` is ordinary code, not an evasion.
    """
    if isinstance(node, ast.Constant):
        if isinstance(node.value, str):
            return node.value
        return node.value.decode("utf-8", "replace") if isinstance(node.value, bytes) else None
    if isinstance(node, ast.Name):
        return env.get(node.id)
    if isinstance(node, ast.Attribute):
        return "/" if _dotted(node) in ("os.sep", "os.path.sep") else None
    if isinstance(node, ast.JoinedStr):
        parts = [
            _fold_str(p.value if isinstance(p, ast.FormattedValue) else p, env) for p in node.values
        ]
        return None if any(p is None for p in parts) else "".join(parts)  # type: ignore[arg-type]
    if isinstance(node, ast.BinOp):
        left, right = _fold_str(node.left, env), _fold_str(node.right, env)
        if isinstance(node.op, ast.Add) and left is not None and right is not None:
            return left + right
        if isinstance(node.op, ast.Div) and left is not None and right is not None:
            return f"{left}/{right}"  # Path("~") / "dataset"
        if isinstance(node.op, ast.Mod) and left is not None:
            args = node.right.elts if isinstance(node.right, ast.Tuple) else [node.right]
            vals = [_fold_str(a, env) for a in args]
            if any(v is None for v in vals):
                return None
            try:
                return left % tuple(vals)
            except (TypeError, ValueError, KeyError):
                return None
    if isinstance(node, ast.Subscript):  # "TESATAD_NC"[::-1]
        base = _fold_str(node.value, env)
        if base is None or not isinstance(node.slice, ast.Slice):
            return None
        bounds: list[int | None] = []
        for part in (node.slice.lower, node.slice.upper, node.slice.step):
            if part is None:
                bounds.append(None)
                continue
            bound = _fold_int(part)
            if bound is None:
                return None
            bounds.append(bound)
        return base[slice(*bounds)]
    if isinstance(node, ast.Call):
        return _fold_call(node, env)
    return None


def _fold_call(node: ast.Call, env: dict[str, str]) -> str | None:
    name = _dotted(node.func)
    args = [_fold_str(a, env) for a in node.args]
    if name in ("Path", "pathlib.Path", "str") and len(args) == 1:
        return args[0]
    if name == "chr" and len(node.args) == 1:
        code = _fold_int(node.args[0])
        return None if code is None else chr(code)
    if name in ("os.path.join", "posixpath.join"):
        return None if any(a is None for a in args) else "/".join(args)  # type: ignore[arg-type]
    if not isinstance(node.func, ast.Attribute):
        return None
    recv = _fold_str(node.func.value, env)
    if recv is None:
        return None
    if node.func.attr == "decode":
        return recv
    if node.func.attr == "join" and len(node.args) == 1:
        seq = node.args[0]
        if not isinstance(seq, ast.List | ast.Tuple):
            return None
        items = [_fold_str(e, env) for e in seq.elts]
        return None if any(i is None for i in items) else recv.join(items)  # type: ignore[arg-type]
    if node.func.attr == "format":
        if any(a is None for a in args):
            return None
        try:
            return recv.format(*args)
        except (IndexError, KeyError, ValueError):
            return None
    return None


def _literal_env(tree: ast.AST) -> dict[str, str]:
    """Names bound exactly once, anywhere in the file, to a foldable string literal.

    Two passes so a relay (``_A = "CN_"``; ``_B = "DATASET"``; ``_E = _A + _B``) resolves. A name
    assigned twice is dropped — its value is not decidable here.
    """
    env: dict[str, str] = {}
    for _ in range(2):
        seen: dict[str, int] = {}
        nxt: dict[str, str] = {}
        for node in ast.walk(tree):
            targets = (
                node.targets
                if isinstance(node, ast.Assign)
                else [node.target]
                if isinstance(node, ast.AnnAssign) and node.value is not None
                else []
            )
            for target in targets:
                if not isinstance(target, ast.Name):
                    continue
                seen[target.id] = seen.get(target.id, 0) + 1
                folded = _fold_str(node.value, env)  # type: ignore[arg-type]
                if folded is not None:
                    nxt[target.id] = folded
        env = {k: v for k, v in nxt.items() if seen.get(k) == 1}
    return env


def _split_marker_evasions(path: Path) -> list[str]:
    """Composite string expressions whose *folded* value hits a raw marker.

    ``"CN_" + "DATASET"`` evaluates to a raw marker but neither half is one, so the constant scan
    above sees nothing — twelve pods used exactly that. Reporting only the outermost composite
    keeps one hit per expression; bare literals are :func:`_l0_hits`' business, not this one's.

    What this does NOT catch, stated plainly so nobody mistakes it for a wall: anything whose value
    exists only at runtime — ``os.environ["HOME"] + "/dataset"``, a marker read from a data file,
    ``base64``/``rot13``, ``getattr`` gymnastics. A determined evader wins; this stops the slip-of-the-hand
    recurrence and the lazy dodge. The actual defense is that :mod:`quant.data.cn_ashare` exists,
    so widening the door is easier than climbing the window.
    """
    return _split_marker_evasions_in(path.read_text(encoding="utf-8"), str(path.relative_to(REPO)))


def _split_marker_evasions_in(source: str, label: str) -> list[str]:
    tree = ast.parse(source)
    env = _literal_env(tree)
    hits: list[str] = []

    def visit(node: ast.AST) -> None:
        if isinstance(node, ast.Constant | ast.Name):
            return  # a bare literal / a name is not an assembly
        folded = _fold_str(node, env)
        if folded is not None and any(marker in folded for marker in RAW_MARKERS):
            hits.append(f"{label}:{getattr(node, 'lineno', 0)}: {folded!r}")
            return  # children are parts of this expression
        for child in ast.iter_child_nodes(node):
            visit(child)

    visit(tree)
    return hits


def _exempt_from_raw_markers(rel: str) -> bool:
    """Files the constant scan already lets name the raw zone outright.

    Exactly the exemptions of :func:`test_src_quant_outside_data_layer_never_touches_l0` and
    :func:`test_research_reads_l2_not_l0`. A file allowed to write ``"~/dataset"`` is not evading
    anything by assembling it, so the two halves of the gate must exempt the same set — otherwise
    the split scan reports the data layer's own honest paths.
    """
    return (
        rel.startswith("src/quant/data/")
        or rel in LEGACY_RAW_READERS | DATA_LAYER_TOOLS | INTRADAY_RAW_READERS
        or rel == f"tests/data/{Path(__file__).name}"  # names the pattern in order to detect it
    )


def test_no_split_marker_evasion() -> None:
    """Reassembling a raw marker from literals is the bypass this gate must not have."""
    hits: list[str] = []
    for root in (REPO / "src", REPO / "research", REPO / "scripts", REPO / "tests"):
        for path in sorted(root.rglob("*.py")):
            if _exempt_from_raw_markers(str(path.relative_to(REPO))):
                continue
            hits.extend(_split_marker_evasions(path))
    assert not hits, (
        "raw-zone markers reassembled from split literals — the layer gate is being dodged, not "
        "satisfied. Call a quant.data.cn_ashare accessor instead:\n" + "\n".join(hits)
    )


# Every way a raw marker can be reassembled from parse-time-known pieces. A guard that only knows
# ONE of these is theatre: the pods' ``"CN_" + "DATASET"`` becomes ``"CN" + "_" + "DATASET"`` for
# one keystroke. Sources live here as text so this file's own AST stays free of assemblies.
ASSEMBLY_FORMS: dict[str, str] = {
    "two-part concat": '_E = "CN_" + "DATASET"\n',
    "three-part concat": '_E = "CN" + "_" + "DATASET"\n',
    "four-part concat": '_E = "C" + "N" + "_" + "DATASET"\n',
    "str.join": '_E = "".join(["CN_", "DATASET"])\n',
    "sep.join": '_E = "_".join(["CN", "DATASET"])\n',
    "f-string": '_P = "CN_"\n_E = f"{_P}DATASET"\n',
    "variable relay": '_A = "CN_"\n_B = "DATASET"\n_E = _A + _B\n',
    "percent format": '_E = "CN_%s" % "DATASET"\n',
    "str.format": '_E = "CN_{}".format("DATASET")\n',
    "os.sep concat": 'import os\n_R = "~" + os.sep + "dataset"\n',
    "Path truediv": 'from pathlib import Path\nR = Path("~") / "dataset"\n',
    "os.path.join": 'import os\nR = os.path.join("~", "dataset")\n',
    "bytes decode": '_E = b"CN_DATASET".decode()\n',
    "reversed literal": '_E = "TESATAD_NC"[::-1]\n',
    "chr arithmetic": '_E = "CN" + chr(95) + "DATASET"\n',
}

# The other half of the bargain: ordinary code that merely *looks* like assembly must stay quiet,
# or the gate gets muted by whoever tires of the false alarms.
RUNTIME_EXPRESSIONS: tuple[str, ...] = (
    'import os\np = os.environ["HOME"] + "/dataset"\n',  # value only exists at runtime
    "from pathlib import Path\np = Path.home() / 'dataset' / 'cn_stock'\n",
    "def f(root, code):\n    return root / f'{code}.parquet'\n",
    "prefix = compute()\np = prefix + '/dataset'\n",
)


def test_split_marker_scan_folds_every_assembly_form() -> None:
    """Positive control: the scan must see through all fifteen, not just the one it was born for."""
    missed = [
        name for name, src in ASSEMBLY_FORMS.items() if not _split_marker_evasions_in(src, name)
    ]
    assert not missed, f"the split-marker scan is one keystroke from useless — missed: {missed}"


def test_split_marker_scan_leaves_runtime_expressions_alone() -> None:
    """Negative control: only parse-time-decidable values fold, so honest code stays green."""
    noisy = [src for src in RUNTIME_EXPRESSIONS if _split_marker_evasions_in(src, "x")]
    assert not noisy, f"false positives on ordinary runtime path building: {noisy}"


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
