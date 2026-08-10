"""``quant.data`` must advertise a front door (qs-e1nu.20).

A 150-file package whose ``__all__`` has length 1 has no interface — it has only
implementation. Every caller therefore reaches into a submodule
(``quant.data.storage.csv_store``, ``quant.data.sources.raw_src``, ...), which means
*every internal file path is load-bearing*: there is no move, rename, or split that a
refactor can make without breaking callers, because nothing was ever declared stable.
That is the precondition this test removes. The names below are the contract; the
module layout underneath them is not.

Scope note — this is deliberately NOT a "everything public must be exported" test.
Over-exporting is the opposite failure: it freezes internals by accident. The list is
the canonical entry points that ``CLAUDE.md`` already documents as the way in
(``load_bars`` / ``ohlcv_panels`` / ``audit_bars`` / ``CsvBarStore`` /
``ensure_remote_baseline`` / ``RawSource`` + ``RawUnavailableError`` / ``SP500Universe``)
plus the ``DataSource`` ABC seam. Anything not listed stays free to move.

Complements ``test_public_api_contract.py``, which scans *every* package for
``__all__``-resolves and no-duplicates. That one asks "is the promise kept?"; this one
asks "is there a promise at all, and is it the right one?" — and additionally pins
*identity*, so a front-door name cannot silently become a different object than the
canonical definition it claims to re-export.
"""

from __future__ import annotations

import importlib
import types

import pytest

#: (front-door name, module that canonically defines it). Identity is asserted against
#: the defining module, so `quant.data.load_bars is quant.data.ingest.load_bars` — a
#: re-export that drifts to a different implementation is a broken contract, not a
#: refactor.
FRONT_DOOR: tuple[tuple[str, str], ...] = (
    # --- the DataSource seam (one of the four ABCs in CLAUDE.md/Architecture) ---
    ("DataSource", "quant.data.base"),
    ("empty_bars", "quant.data.base"),
    # --- bars: the single-symbol read path ---
    ("load_bars", "quant.data.ingest"),
    ("default_source_for", "quant.data.ingest"),
    ("is_intraday", "quant.data.ingest"),
    # --- panel: the canonical cross-sectional entry (CLAUDE.md data-plane rules) ---
    ("ohlcv_panels", "quant.data.panel"),
    # --- audit: "audit before backtest" ---
    ("audit_bars", "quant.data.quality"),
    ("audit_universe", "quant.data.quality"),
    ("DataQualityReport", "quant.data.quality"),
    ("DataQualityError", "quant.data.quality"),
    # --- stores (BarStore implementations callers are told to pass to load_bars) ---
    ("CsvBarStore", "quant.data.storage.csv_store"),
    ("DuckDBStore", "quant.data.storage.duckdb_store"),
    ("ParquetStore", "quant.data.storage.parquet_store"),
    # --- raw: the default source for us/fx/crypto, and its off-host failure mode ---
    ("RawSource", "quant.data.sources.raw_src"),
    ("RawUnavailableError", "quant.data.sources.raw_src"),
    # --- offline/CI baseline provisioning ---
    ("ensure_remote_baseline", "quant.data.provision"),
    # --- PIT equity universe (never today's list on history) ---
    ("SP500Universe", "quant.data.universe"),
)

FRONT_DOOR_NAMES: tuple[str, ...] = tuple(name for name, _ in FRONT_DOOR)


def test_front_door_list_is_not_trivially_small() -> None:
    """Guards the guard: an emptied FRONT_DOOR would make every test below vacuous."""
    assert len(FRONT_DOOR) >= 15, FRONT_DOOR
    assert len(set(FRONT_DOOR_NAMES)) == len(FRONT_DOOR_NAMES), "duplicate front-door name"


def test_data_package_declares_a_front_door() -> None:
    """The regression this ticket exists for: ``__all__`` was ``["DataSource"]``."""
    pkg = importlib.import_module("quant.data")
    exported = set(getattr(pkg, "__all__", ()))
    missing = sorted(set(FRONT_DOOR_NAMES) - exported)
    assert not missing, (
        "quant.data.__all__ does not advertise the canonical entry points "
        f"{missing} — callers are forced to reach into submodules, which freezes "
        "the internal file layout. Add the re-export to src/quant/data/__init__.py."
    )


@pytest.mark.parametrize(("name", "origin"), FRONT_DOOR, ids=FRONT_DOOR_NAMES)
def test_front_door_name_is_the_canonical_object(name: str, origin: str) -> None:
    """A re-export must BE the defining module's object, not a lookalike."""
    pkg = importlib.import_module("quant.data")
    assert hasattr(pkg, name), f"quant.data.{name} missing (declared in __all__?)"

    defining = importlib.import_module(origin)
    assert getattr(pkg, name) is getattr(defining, name), (
        f"quant.data.{name} is not {origin}.{name} — the front door drifted away from "
        "the canonical definition"
    )


def test_front_door_does_not_shadow_submodules() -> None:
    """``from quant.data import ingest`` must still yield the *module*.

    ``quant.data.ingest`` contains a function also named ``ingest``. Re-exporting it at
    package level would bind ``quant.data.ingest`` to the function — and whether the
    caller then gets the function or the module depends on whether anything imported
    the submodule first. Real call sites use the module form, so the collision is a live
    hazard, not a hypothetical: the function is deliberately absent from FRONT_DOOR.
    """
    pkg = importlib.import_module("quant.data")
    for submodule in ("ingest", "registry", "quality", "panel", "base"):
        importlib.import_module(f"quant.data.{submodule}")
        attr = getattr(pkg, submodule)
        assert isinstance(attr, types.ModuleType), (
            f"quant.data.{submodule} resolves to {attr!r}, not the submodule — a "
            "package-level re-export is shadowing it"
        )


def test_front_door_stays_curated() -> None:
    """Over-export is the opposite failure: it freezes internals by accident."""
    pkg = importlib.import_module("quant.data")
    exported = set(getattr(pkg, "__all__", ()))
    extra = sorted(exported - set(FRONT_DOOR_NAMES))
    assert not extra, (
        f"quant.data.__all__ exports {extra}, which this contract does not sanction. "
        "Adding a name to the front door is a promise of stability — add it to "
        "FRONT_DOOR here (with its defining module) in the same change, or keep it "
        "internal."
    )
