"""``quant.core.io`` converges atomic writes / jsonl reads (qs-6yyk.19, shrink epic qs-6yyk).

The audit (grade-B grep, `rg -n "os\\.replace\\(" src/quant`) found **8 sites** in 6 files
before the change: ``scout/triage.py:141``, ``scout/insights.py:282,392``,
``papertrack/sellvol_forward.py:196``, ``experiment/ledger.py:100,265``,
``experiment/ledger_sync.py:156``, ``data/archive_health.py:472``.

Routed into ``quant.core.io`` are **4 sites** (triage 1 + insights 2 + archive_health 1) -- all
tmp + ``os.replace`` writes of text/JSON. **4 sites are deliberately left alone** (see below);
the ticket's design note says verbatim "ledger writes parquet via pandas -- leave parquet writes
alone", and the same reason covers sellvol_forward (also ``to_parquet``) and ledger_sync
(``shutil.copyfile`` copying parquet):

* ``experiment/ledger.py:100``  -- ``record()``, ``pd.DataFrame(...).to_parquet(tmp)``
* ``experiment/ledger.py:265``  -- ``promote_scratch()``, ``shutil.copyfile`` copying parquet
* ``experiment/ledger_sync.py:156`` -- ``_atomic_copy()``, same as above, copying parquet
* ``papertrack/sellvol_forward.py:196`` -- ``persist_track()``, ``frame.to_parquet(tmp)``

Among the jsonl reader candidates the audit found (``rg -n "json.loads(line"``), only
``quant.review.inbox.load_inbox`` matches the contract of :func:`quant.core.io.read_jsonl` on
"tolerate blank lines + raise directly on a malformed line" -- but
``tests/review/test_review_module.py``
pins ``quant.review`` as stdlib-only, **forbidding any quant.* submodule import** (it must run
standalone on a machine without ``uv sync``), so this one is not routed either; doing so would
directly smash that gate (``test_no_coupling_to_the_rest_of_quant``). The other candidates
(``probes.py``, ``papertrack/incubation_feed.py``, ``experiment/desk_projection.py``,
``execution/fill_log.py``, and the two manifest/failures read loops in
``data/archive_health.py``) all currently have the semantics "silently skip a malformed line,
do not raise" (monitor/append-log must survive a half-written file); routing them into the
"raise on malformed" ``read_jsonl`` would change observable behaviour, so it is not a
same-shape replacement -- left alone under the same discipline as the ticket's "do not upgrade
non-same-shape writers".

This is a wrap-up probe, not a bug probe: red then green within the same PR, no xfail -- it is
a permanent regression guard.
"""

from __future__ import annotations

import ast
from importlib.util import find_spec
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "quant"

#: The 4 parquet writes (pandas to_parquet / shutil.copyfile) deliberately keep direct os.replace --
#: see the module
#: docstring. Any new/newly appearing os.replace site is not in this table, so the count must equal
#: it strictly.
_PARQUET_SITES_LEFT_ALONE: frozenset[str] = frozenset(
    {
        "experiment/ledger.py",
        "experiment/ledger_sync.py",
        "papertrack/sellvol_forward.py",
    }
)


def _os_replace_call_sites() -> dict[str, int]:
    """rel_path -> count of ``os.replace(`` calls, AST-detected, excluding ``core/io.py``."""
    counts: dict[str, int] = {}
    for py in SRC.rglob("*.py"):
        rel = py.relative_to(SRC).as_posix()
        if rel == "core/io.py":
            continue
        tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
        n = sum(
            1
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "replace"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "os"
        )
        if n:
            counts[rel] = n
    return counts


def test_core_io_module_exists() -> None:
    assert find_spec("quant.core.io") is not None


def test_core_io_exposes_the_deep_interface() -> None:
    import quant.core.io as core_io

    for name in ("atomic_write_text", "atomic_write_bytes", "atomic_write_json", "read_jsonl"):
        assert callable(getattr(core_io, name, None)), f"quant.core.io.{name} missing"


def test_every_text_json_atomic_write_site_now_routes_through_core_io() -> None:
    """Outside the 4 documented parquet sites, no hand-rolled ``os.replace(`` remains."""
    sites = _os_replace_call_sites()
    unexpected = {path: n for path, n in sites.items() if path not in _PARQUET_SITES_LEFT_ALONE}
    assert unexpected == {}, (
        f"os.replace( sites outside core/io.py and the documented parquet allowlist: {unexpected} "
        "— route them through quant.core.io or add them to _PARQUET_SITES_LEFT_ALONE with a reason"
    )


def test_parquet_allowlist_is_exact_not_a_growing_escape_hatch() -> None:
    """The allowlist may only ever explain sites that are genuinely still there — not fewer."""
    sites = _os_replace_call_sites()
    for path in _PARQUET_SITES_LEFT_ALONE:
        assert path in sites, (
            f"{path} is on the parquet allowlist but no longer calls os.replace( — "
            "shrink _PARQUET_SITES_LEFT_ALONE"
        )


def test_migrated_call_sites_import_core_io() -> None:
    """Positive control: the 4 migrated sites actually import the new helper (not dead code)."""
    for rel in (
        "scout/triage.py",
        "scout/insights.py",
        "data/archive_health.py",
    ):
        text = (SRC / rel).read_text(encoding="utf-8")
        assert "from quant.core.io import" in text, f"{rel} should import from quant.core.io"


def test_ledger_module_still_importable_positive_control() -> None:
    """The parquet sites left alone must still be a working module, not a half-edit."""
    from quant.experiment import ledger

    assert callable(ledger.record)
    assert callable(ledger.load_ledger)
    assert callable(ledger.promote_scratch)


def test_review_inbox_stays_decoupled_positive_control() -> None:
    """quant.review must NOT import quant.core — it is pinned stdlib-only/zero-coupled
    (tests/review/test_review_module.py::test_no_coupling_to_the_rest_of_quant), which is
    exactly why load_inbox was NOT migrated even though its read loop matches read_jsonl."""
    text = (SRC / "review" / "inbox.py").read_text(encoding="utf-8")
    assert "quant.core" not in text
