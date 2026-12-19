"""Duplicate implementations (DUPLICATE) in the data domain were moved out of the production
package (qs-6yyk.1, shrink 2026-08).

The audit (D2/D5/D6/D7/D8/D10/D13) originally listed seven groups of modules by "statically zero
importers". The user's criterion (2026-08-18) narrowed the scope: **statically zero importers !=
unused** -- agents often import a tool ad hoc to fetch a result without leaving a record; the
shrink may only delete RETIRED / OUTDATED / DUPLICATE, and capability-type tools are neither
deleted nor migrated. So this ticket ended up touching only two DUPs:

* ``quant.data.sources.yfinance_src`` -- same backend as ``yahoo_chart``, never in
  ``_SOURCE_BUILDERS`` -> deleted
* ``quant.data.storage.parquet_store`` + ``ingest.ingest(parquet=)`` + ``quant ingest --parquet``
  -- four bar stores for one concept, IntradayStore already persists to parquet -> deleted

In addition ``quant.data.tick.nautilus_bars`` was only the R-vs-N parity oracle of two tests ->
moved into ``tests/helpers`` (the oracle is still there, so no capability is deleted).

Five items **restored per the user's criterion, byte-for-byte identical to origin/main** (they
changed from negative assertions into positive controls that pin "still there"):
``options/reconcile``, ``openbb/fundamental_src`` + ``to_fundamentals``, ``universe_pipeline``,
``sources/gecko_src``, ``storage/r2_artifacts``.

This probe was written **before** the work (ADR-0012): at that moment every negative claim was
red; after the deletions it is green and stays as a permanent regression guard -- whoever adds a
DUP module back into ``src/`` turns it red again.

The positive controls pin the KEEP list: ``tick/aggregate`` (the R implementation used by
VectorEngine), ``CsvBarStore`` (the only backend of the CI baseline), the ``yahoo`` builder and
the EODHD family **must still be there** -- otherwise "find_spec is None" could merely mean the
whole ``quant.data`` is broken, not that these modules were deleted.
"""

from __future__ import annotations

import importlib.util
import inspect
from pathlib import Path

import pytest

from quant.data import ingest

_REPO_ROOT = Path(__file__).resolve().parents[2]

_REMOVED_FROM_SRC = (
    "quant.data.sources.yfinance_src",
    "quant.data.storage.parquet_store",
    "quant.data.tick.nautilus_bars",
)

_KEPT_IN_SRC = (
    # Five items restored per the user criterion (2026-08-18): capability tools; statically zero
    # importers does not mean unused
    "quant.data.options.reconcile",
    "quant.data.openbb.fundamental_src",
    "quant.data.openbb.to_fundamentals",
    "quant.data.universe_pipeline",
    "quant.data.sources.gecko_src",
    "quant.data.storage.r2_artifacts",
    # Original KEEP list
    "quant.data.tick.aggregate",
    "quant.data.storage.csv_store",
    "quant.data.storage.duckdb_store",
    "quant.data.storage.intraday_store",
    "quant.data.sources.eodhd_eod_src",
    "quant.data.sources.eodhd_intraday_src",
    "quant.data.sources.yahoo_chart_src",
    "quant.data.options.provider",
    "quant.data.openbb.source",
)


@pytest.mark.parametrize("module", _REMOVED_FROM_SRC)
def test_the_zero_consumer_module_is_gone_from_the_production_package(module: str) -> None:
    """Core contract: modules judged DUPLICATE no longer live in ``src/quant``."""
    assert importlib.util.find_spec(module) is None, f"{module} still importable from src/"


def test_ingest_no_longer_takes_a_parquet_side_store() -> None:
    """``ingest.ingest(parquet=)`` was the only production entry to ParquetStore; the store is gone,
    so the parameter goes too.
    """
    assert "parquet" not in inspect.signature(ingest.ingest).parameters


def test_the_ingest_cli_no_longer_offers_parquet() -> None:
    """``quant ingest --parquet`` is the CLI face of the same concept."""
    from quant.data.commands import ingest as ingest_cmd

    names = {opt for p in ingest_cmd.params for opt in p.opts}
    assert "--parquet" not in names


def test_the_public_data_namespace_no_longer_exports_parquet_store() -> None:
    import quant.data as data
    import quant.data.storage as storage

    assert "ParquetStore" not in data.__all__
    assert "ParquetStore" not in storage.__all__


def test_no_test_file_still_imports_the_removed_modules() -> None:
    """Deleting a module without its tests leaves collection failures from ImportError -- pin that
    too.
    """
    hits: list[str] = []
    for path in (_REPO_ROOT / "tests").rglob("*.py"):
        if path.name == Path(__file__).name:
            continue
        text = path.read_text(encoding="utf-8")
        hits.extend(f"{path}:{m}" for m in _REMOVED_FROM_SRC if m in text)
    assert hits == []


@pytest.mark.parametrize("module", _KEPT_IN_SRC)
def test_the_keep_list_is_still_importable_positive_control(module: str) -> None:
    """Positive control: ``find_spec`` finds the KEEP list (including the five restored per the
    user's criterion) -- the Nones above do not mean the whole package is broken, and the
    restored items really are still there."""
    assert importlib.util.find_spec(module) is not None


def test_the_yahoo_and_eodhd_builders_are_still_registered_positive_control() -> None:
    """Positive control: ``yfinance`` was never in ``_SOURCE_BUILDERS``; ``yahoo`` / ``eodhd`` are
    still there.
    """
    assert "yahoo" in ingest._SOURCE_BUILDERS
    assert "eodhd" in ingest._SOURCE_BUILDERS
    assert "yfinance" not in ingest._SOURCE_BUILDERS


def test_the_ingest_cli_still_offers_its_other_options_positive_control() -> None:
    """Positive control: ``--parquet`` is gone but ``--timeframe`` / ``--exchange`` remain -- the
    command was not hollowed out.
    """
    from quant.data.commands import ingest as ingest_cmd

    names = {opt for p in ingest_cmd.params for opt in p.opts}
    assert {"--timeframe", "--exchange", "--start"} <= names
