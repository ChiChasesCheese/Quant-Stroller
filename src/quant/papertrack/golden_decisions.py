"""golden_decisions — the qs-x8s7 committed decision-sequence fixtures for ``BOOK_REGISTRY``.

Packaged under ``quant.papertrack`` (importable by ``quant.cli`` and the test suite) rather than
living only under the repo's unpackaged ``research/`` directory: an installed console-script
entry point (``quant``, via ``pyproject.toml``'s ``[project.scripts]``) does not put the repo's
``research/`` on ``sys.path`` the way pytest's rootdir insertion does, so a CLI command that
imports from ``research.*`` breaks the moment it is run as the real installed command rather
than under pytest. ``research/gen_golden_decisions.py`` is now a thin script wrapping
:func:`generate_all`.

Lives in ``quant.papertrack`` rather than ``quant.experiment`` (where ``replay_decisions.py``,
its book-agnostic sibling, lives) for a module-graph reason, not a stylistic one: this module
needs ``BOOK_REGISTRY`` and ``BookSpec`` by name, and ``quant.papertrack`` already imports
``quant.experiment`` (``reconcile``) — the reverse direction would close a cycle the acyclic
contract forbids, and (transitively, via ``BOOK_REGISTRY`` -> ``certify_book`` ->
``quant.strategy.contract``) would also reach the ``_tradable_seal`` module from a package that
contract explicitly forbids reaching it from. ``quant.papertrack`` is the sanctioned door to
that seal (through ``certify_book``); ``quant.experiment`` is not.

See ``quant.experiment.replay_decisions`` for the book-agnostic replay/diff primitives this
module applies to one committed convention: which panel window feeds each registered book's
golden fixture under ``research/golden/decisions/<book>.jsonl``.

Debugging note: a ``PanelFingerprintMismatchError`` against these fixtures does not always mean
a book's behavior changed. First check whether ``.baseline_cache`` was cold-rebuilt/
re-provisioned since the fixture was last generated — a vendor's adjusted price series can shift
wholesale on a new split/dividend event, moving the panel (and its fingerprint) with zero code
diff on either side (see ``quant.experiment.replay_decisions``'s error message for the same
cross-platform-precedent framing).
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.replay_decisions import (
    DecisionSequence,
    mark_dates,
    replay_decisions,
    write_jsonl,
)
from quant.papertrack.books import BOOK_REGISTRY
from quant.papertrack.spec import BookSpec
from quant.papertrack.track import load_field_panels

#: repo root: src/quant/papertrack/golden_decisions.py -> papertrack -> quant -> src -> root
_REPO_ROOT = Path(__file__).resolve().parents[3]
GOLDEN_ROOT = _REPO_ROOT / "research" / "golden" / "decisions"

# Full panel history feeds each book's lookback warm-up (e.g. us_diversified's 240-day momentum
# window); only WINDOW_START..WINDOW_END is actually EMITTED into the golden file, keeping it
# small and diffable (target_weights is causal, so narrowing the emitted window changes nothing
# any individual decision computes — see replay_decisions()'s docstring caveat).
PANEL_START = datetime(2005, 1, 1, tzinfo=UTC)
PANEL_END = datetime(2023, 12, 31, tzinfo=UTC)
WINDOW_START = pd.Timestamp("2023-01-01", tz="UTC")
WINDOW_END = pd.Timestamp("2023-12-31", tz="UTC")


def golden_path(book: str) -> Path:
    return GOLDEN_ROOT / f"{book}.jsonl"


def build_panel(spec: BookSpec, store: CsvBarStore | None = None) -> dict[str, pd.DataFrame]:
    """Full-history field panel for ``spec``'s universe, read-only from the local baseline cache."""
    return load_field_panels(spec, PANEL_START, PANEL_END, store or CsvBarStore())


def window_dates(spec: BookSpec, panel: dict[str, pd.DataFrame]) -> pd.DatetimeIndex:
    """The subset of ``mark_dates`` actually emitted into the golden file."""
    dates = mark_dates(panel, spec.mark_fields)
    return dates[(dates >= WINDOW_START) & (dates <= WINDOW_END)]


def replay_for_golden(book: str, store: CsvBarStore | None = None) -> DecisionSequence:
    """Build one book's decision sequence exactly as the golden test will re-derive it."""
    spec = BOOK_REGISTRY[book]()
    panel = build_panel(spec, store)
    dates = window_dates(spec, panel)
    return replay_decisions(spec, panel, dates=dates)


def generate(book: str, store: CsvBarStore | None = None) -> Path:
    """(Re)write ``book``'s golden fixture from a fresh replay. Returns the path written."""
    seq = replay_for_golden(book, store)
    path = golden_path(book)
    write_jsonl(seq, path)
    return path


def generate_all(store: CsvBarStore | None = None) -> list[Path]:
    """(Re)write every registered book's golden fixture. Returns the paths written, in order."""
    store = store or CsvBarStore()
    return [generate(book, store) for book in sorted(BOOK_REGISTRY)]
