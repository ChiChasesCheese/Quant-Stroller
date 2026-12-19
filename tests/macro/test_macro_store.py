"""MacroStore: git-friendly per-series CSV, append+dedup, fetch-envelope tracking."""

from __future__ import annotations

import pandas as pd
import pytest

from quant.data.macro.base import MACRO_COLS
from quant.data.macro.store import MacroStore


def _long(series_id: str, dates: list[str], values: list[float]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "series_id": series_id,
            "date": pd.to_datetime(dates, utc=True),
            "value": values,
        }
    )[MACRO_COLS]


def test_write_read_roundtrip(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = MacroStore(root=tmp_path)
    store.write(_long("UST10Y", ["2024-06-03", "2024-06-04"], [4.4, 4.33]))
    df = store.read(["UST10Y"])
    assert list(df.columns) == MACRO_COLS
    assert df["value"].tolist() == [4.4, 4.33]
    assert df["date"].dt.tz is not None


def test_write_is_idempotent_dedup_on_date(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = MacroStore(root=tmp_path)
    store.write(_long("VIX", ["2024-06-03", "2024-06-04"], [13.0, 13.1]))
    store.write(_long("VIX", ["2024-06-04", "2024-06-05"], [13.15, 13.2]))  # 06-04 re-stated
    df = store.read(["VIX"])
    assert df["date"].dt.date.astype(str).tolist() == ["2024-06-03", "2024-06-04", "2024-06-05"]
    assert df.set_index("date")["value"].iloc[1] == 13.15  # last write wins


def test_read_filters_series_and_range(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = MacroStore(root=tmp_path)
    store.write(_long("UST10Y", ["2024-06-03", "2024-06-04", "2024-06-05"], [1.0, 2.0, 3.0]))
    store.write(_long("VIX", ["2024-06-03"], [13.0]))
    df = store.read(
        ["UST10Y"],
        start=pd.Timestamp("2024-06-04", tz="UTC"),
        end=pd.Timestamp("2024-06-05", tz="UTC"),
    )
    assert df["series_id"].unique().tolist() == ["UST10Y"]
    assert df["value"].tolist() == [2.0, 3.0]


def test_coverage(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = MacroStore(root=tmp_path)
    assert store.coverage("UST10Y") == (None, None)
    store.write(_long("UST10Y", ["2024-06-03", "2024-06-05"], [1.0, 3.0]))
    lo, hi = store.coverage("UST10Y")
    assert lo == pd.Timestamp("2024-06-03", tz="UTC")
    assert hi == pd.Timestamp("2024-06-05", tz="UTC")


def test_fetched_envelope_tracking(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = MacroStore(root=tmp_path)
    assert store.fetched_envelope("UST10Y") == (None, None)
    store.record_fetch(
        "UST10Y", pd.Timestamp("2024-01-01", tz="UTC"), pd.Timestamp("2024-06-30", tz="UTC")
    )
    lo, hi = store.fetched_envelope("UST10Y")
    assert lo == pd.Timestamp("2024-01-01", tz="UTC")
    assert hi == pd.Timestamp("2024-06-30", tz="UTC")


def test_read_missing_series_empty(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = MacroStore(root=tmp_path)
    df = store.read(["NOPE"])
    assert df.empty
    assert list(df.columns) == MACRO_COLS


def test_write_rejects_naive_dates_fail_loud(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Write-side enforcement (qs-eeg 2): a naive date raises TypeError before hitting disk, rather
    than being silently localized with utc=True."""
    store = MacroStore(root=tmp_path)
    naive = pd.DataFrame(
        {"series_id": ["VIX"], "date": pd.to_datetime(["2024-06-03"]), "value": [13.0]}
    )
    with pytest.raises(TypeError, match="tz-aware"):
        store.write(naive)


def test_write_accepts_mixed_offset_aware_dates(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Regression pin for valid input (review finding): mixed-offset strings across DST are all
    tz-aware and must still be normalized to UTC on disk, not crash the guard with
    AttributeError."""
    store = MacroStore(root=tmp_path)
    mixed = pd.DataFrame(
        {
            "series_id": ["VIX", "VIX"],
            "date": ["2024-03-08 00:00:00-05:00", "2024-03-12 00:00:00-04:00"],
            "value": [14.0, 15.0],
        }
    )
    assert store.write(mixed) == 2
    df = store.read(["VIX"])
    assert df["date"].dt.tz is not None
    assert len(df) == 2


def test_write_naive_rejected_before_any_series_persists(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Frame-level validation (review finding): any naive violation in a multi-series frame ->
    the whole frame is rejected, not blowing up only after the earlier series are written
    (partial-write window)."""
    store = MacroStore(root=tmp_path)
    frame = pd.DataFrame(
        {
            "series_id": ["AAA", "ZZZ"],
            "date": [pd.Timestamp("2024-06-03", tz="UTC"), pd.Timestamp("2024-06-03")],
            "value": [1.0, 2.0],
        }
    )
    with pytest.raises(TypeError, match="tz-aware"):
        store.write(frame)
    assert not (tmp_path / "AAA.csv").exists()


def test_relative_root_is_repo_anchored_not_cwd_anchored(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """A relative root anchors at PROJECT_ROOT and does not drift with cwd (qs-e1nu.31).

    `MacroStore(root="market_data/macro")` has 18 call sites in the repo (a dozen scripts in
    research/, the dashboard, CLI defaults). They all mean "the committed repo", not "whichever
    directory I happened to launch from".
    """
    from quant.config import PROJECT_ROOT

    monkeypatch.chdir(tmp_path)

    assert MacroStore(root="market_data/macro").root == PROJECT_ROOT / "market_data" / "macro"
    assert MacroStore().root == PROJECT_ROOT / "market_data" / "macro"
    # absolute path unchanged
    assert MacroStore(root=tmp_path / "scratch").root == tmp_path / "scratch"


def test_constructing_a_store_creates_nothing(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Constructing the store touches no filesystem -- the directory is created on the write path
    (qs-e1nu.31).

    Read-only callers (web's dataset list, offline's short_rate_series) must not leave an empty
    directory in someone else's tree just for "asking whether it exists".
    """
    root = tmp_path / "not_yet"
    store = MacroStore(root=root)
    assert not root.exists()

    assert store.read(["VIX"]).empty
    assert store.coverage("VIX") == (None, None)
    assert store.fetched_envelope("VIX") == (None, None)
    assert not root.exists()  # still absent after three read operations

    store.write(_long("VIX", ["2024-06-03"], [13.0]))
    assert root.is_dir()  # created on write
