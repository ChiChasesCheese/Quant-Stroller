"""Front door for the data plane (qs-e1nu.20).

The names re-exported here are ``quant.data``'s interface. Everything else under
``quant/data/`` is implementation: free to move, rename, split, or merge without
notice. Callers should import from ``quant.data`` rather than from a submodule —
``from quant.data import load_bars, CsvBarStore`` — so that internal layout stays a
refactoring degree of freedom instead of a compatibility constraint.

The contract (which names, and that each one still *is* its canonical definition)
is pinned in ``tests/architecture/test_data_front_door.py``. Adding a name here is a
promise of stability, so the list is deliberately short: the documented entry points
from ``CLAUDE.md``'s data-plane rules plus the ``DataSource`` ABC seam. What each one
is for:

* ``DataSource`` / ``empty_bars`` — the ABC seam every adapter implements.
* ``load_bars`` / ``default_source_for`` / ``is_intraday`` — the single-symbol read path.
* ``ohlcv_panels`` — the canonical cross-sectional entry.
* ``audit_bars`` / ``audit_universe`` / ``DataQualityReport`` / ``DataQualityError`` —
  run before any backtest.
* ``CsvBarStore`` / ``DuckDBStore`` / ``ParquetStore`` — the stores callers pass to
  ``load_bars``.
* ``RawSource`` / ``RawUnavailableError`` — default source for us/fx/crypto; raises
  off-host rather than silently falling back to a vendor.
* ``ensure_remote_baseline`` — offline/CI baseline provisioning.
* ``SP500Universe`` — PIT equity universe (never today's list on history).

Deliberately NOT re-exported: ``quant.data.ingest``'s ``ingest()`` function. The
submodule ``quant.data.ingest`` shares its name, and binding the function at package
level would make ``from quant.data import ingest`` return the function or the module
depending on import order. Call it as ``quant.data.ingest.ingest``.
"""

from quant.data.base import DataSource, empty_bars
from quant.data.ingest import default_source_for, is_intraday, load_bars
from quant.data.panel import ohlcv_panels
from quant.data.provision import ensure_remote_baseline
from quant.data.quality import (
    DataQualityError,
    DataQualityReport,
    audit_bars,
    audit_universe,
)
from quant.data.sources.raw_src import RawSource, RawUnavailableError
from quant.data.storage.csv_store import CsvBarStore
from quant.data.storage.duckdb_store import DuckDBStore
from quant.data.storage.parquet_store import ParquetStore
from quant.data.universe import SP500Universe

# Sorted, not grouped (RUF022). The grouping is in the docstring above.
__all__ = [
    "CsvBarStore",
    "DataQualityError",
    "DataQualityReport",
    "DataSource",
    "DuckDBStore",
    "ParquetStore",
    "RawSource",
    "RawUnavailableError",
    "SP500Universe",
    "audit_bars",
    "audit_universe",
    "default_source_for",
    "empty_bars",
    "ensure_remote_baseline",
    "is_intraday",
    "load_bars",
    "ohlcv_panels",
]
