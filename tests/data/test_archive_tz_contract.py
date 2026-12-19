"""EODHD archiver write-side timezone contract enforcement (qs-eeg).

The contracts declare (config/data_contracts/): us.eod `timezone: naive (exchange date)`,
us.intraday `timezone: UTC (via timestamp)`. The archiver is raw's only writer and must assert
the declared convention before writing to disk -- vendor drift (the date column suddenly
carrying a tz offset / intraday losing its timestamp column) must fail loud, never be silently
written into raw.

Loaded via importlib because scripts/ is not an importable package.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pandas as pd
import pytest

_SPEC = importlib.util.spec_from_file_location(
    "eodhd_archive", Path(__file__).resolve().parents[2] / "scripts" / "eodhd_archive.py"
)
assert _SPEC and _SPEC.loader
archive = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(archive)


def test_assert_dates_naive_passes_plain_exchange_dates() -> None:
    df = pd.DataFrame({"date": ["2024-06-03", "2024-06-04"], "close": [1.0, 2.0]})
    archive._assert_dates_naive(df, "eod/US/AAPL")  # no raise


def test_assert_dates_naive_rejects_tz_offset_dates() -> None:
    """Contract declares naive (exchange date): vendor suddenly gives dates with an offset -> fail-
    loud."""
    df = pd.DataFrame({"date": ["2024-06-03T00:00:00+02:00"], "close": [1.0]})
    with pytest.raises(ValueError, match="naive"):
        archive._assert_dates_naive(df, "eod/US/AAPL")
    zulu = pd.DataFrame({"date": ["2024-06-03T00:00:00Z"], "close": [1.0]})
    with pytest.raises(ValueError, match="naive"):
        archive._assert_dates_naive(zulu, "eod/US/AAPL")


def test_assert_dates_naive_noop_without_date_column() -> None:
    archive._assert_dates_naive(pd.DataFrame({"code": ["AAPL"]}), "symbol-list")  # no raise


def test_assert_dates_naive_rejects_negative_offset_and_aware_dtype() -> None:
    """Regression pin found in review: negative offsets (US Eastern -05:00/-04:00, the most likely
    form of vendor drift) and tz-aware datetime64 columns must be stopped by the write side
    just like positive offsets, not only the positive ones."""
    eastern = pd.DataFrame({"date": ["2024-06-03T00:00:00-05:00"], "close": [1.0]})
    with pytest.raises(ValueError, match="naive"):
        archive._assert_dates_naive(eastern, "eod/US/AAPL")
    aware = pd.DataFrame(
        {"date": pd.to_datetime(["2024-06-03"]).tz_localize("America/New_York"), "close": [1.0]}
    )
    with pytest.raises(ValueError, match="naive"):
        archive._assert_dates_naive(aware, "eod/US/AAPL")


def test_assert_intraday_epoch_requires_integer_timestamp() -> None:
    """Contract declares UTC (via timestamp): the epoch column of a fresh vendor frame is the
    carrier of the tz; missing / wrong type -> fail-loud, no more silent fallback to
    df.columns[0]."""
    good = pd.DataFrame({"timestamp": [1719321000, 1719321060], "close": [1.0, 2.0]})
    archive._assert_intraday_epoch(good, "AAPL.US")  # no raise
    missing = pd.DataFrame({"datetime": ["2024-06-25 13:30"], "close": [1.0]})
    with pytest.raises(ValueError, match="timestamp"):
        archive._assert_intraday_epoch(missing, "AAPL.US")
    wrong_type = pd.DataFrame({"timestamp": ["2024-06-25"], "close": [1.0]})
    with pytest.raises(ValueError, match="timestamp"):
        archive._assert_intraday_epoch(wrong_type, "AAPL.US")


def test_pull_intraday_tolerates_legacy_parquet_without_epoch(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Regression pin found in review: the contract check applies only to fresh vendor frames;
    merging with legacy parquet written by the old fallback (no timestamp column -> float64 after
    concat) must not raise, otherwise that symbol's archive would stall permanently and burn the
    full API budget again every day."""
    arch = archive.Archiver(tmp_path, "k", archive.Budget("k", 10**9))
    legacy_dir = tmp_path / "raw" / "eodhd" / "intraday" / "1m"
    legacy_dir.mkdir(parents=True)
    pd.DataFrame({"datetime": ["2024-06-24 13:30"], "close": [99.0]}).to_parquet(
        legacy_dir / "AAPL.US.parquet", index=False
    )
    fresh_rows = [{"timestamp": 1719321000, "close": 100.0}]
    monkeypatch.setattr(arch, "_get", lambda *a, **k: fresh_rows)
    n = arch._pull_intraday("AAPL.US", "1m", 1)
    assert n == 2  # legacy row + fresh row merged, not raised


def test_refresh_eod_asserts_fresh_not_stored_history(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Regression pin found in review: the incremental path asserts only on fresh (the new data
    about to be written); historical stock was validated when written, so a tainted legacy file
    must not permanently crash the whole t1 tier's daily incremental refresh, while vendor
    drift inside fresh must be stopped on the spot."""
    arch = archive.Archiver(tmp_path, "k", archive.Budget("k", 10**9))
    path = tmp_path / "raw" / "eodhd" / "eod" / "US" / "AAPL.parquet"
    path.parent.mkdir(parents=True)
    pd.DataFrame({"date": ["2024-06-03"], "close": [1.0], "adjusted_close": [1.0]}).to_parquet(
        path, index=False
    )
    drifted = [{"date": "2024-06-04T00:00:00-05:00", "close": 2.0, "adjusted_close": 2.0}]
    monkeypatch.setattr(arch, "_get", lambda *a, **k: drifted)
    with pytest.raises(ValueError, match="naive"):
        arch._refresh_eod("US", "AAPL", path)
