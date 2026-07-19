from datetime import UTC, datetime

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore
from quant.data.storage.duckdb_store import DuckDBStore
from quant.data.storage.parquet_store import ParquetStore


def _sample_df() -> pd.DataFrame:
    idx = pd.date_range("2024-01-02", periods=3, freq="D", tz="UTC")
    return pd.DataFrame(
        {
            "ts": idx,
            "open": [100.0, 101.0, 102.0],
            "high": [101.0, 102.0, 103.0],
            "low": [99.0, 100.0, 101.0],
            "close": [100.5, 101.5, 102.5],
            "volume": [1000.0, 1100.0, 1200.0],
        }
    )


def test_duckdb_roundtrip(tmp_path) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "t.duckdb"
    store = DuckDBStore(path=path)
    sym = Symbol.parse("us.stock.AAPL")
    n = store.write_bars(sym, "1d", _sample_df())
    assert n == 3
    df = store.read_bars(sym, "1d")
    assert len(df) == 3
    assert df["close"].tolist() == [100.5, 101.5, 102.5]
    # idempotent upsert
    store.write_bars(sym, "1d", _sample_df())
    assert len(store.read_bars(sym, "1d")) == 3
    store.close()


def test_duckdb_read_bars_ts_is_utc(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """DuckDB returns TIMESTAMPTZ in the *session-local* tz; read_bars must hand back
    the repo-wide convention (tz-aware UTC, like every other store) so a store swap
    can never change what a backtest sees. coverage() already normalizes — this pins
    the same contract for the bars themselves."""
    store = DuckDBStore(path=tmp_path / "utc.duckdb")
    sym = Symbol.parse("us.stock.AAPL")
    store.write_bars(sym, "1d", _sample_df())
    ts = store.read_bars(sym, "1d")["ts"]
    assert str(ts.dt.tz) == "UTC"
    assert ts.tolist() == list(pd.date_range("2024-01-02", periods=3, freq="D", tz="UTC"))
    store.close()


def test_stores_agree_on_bar_dtypes(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """The same bars read back from any store must carry identical dtypes — ts as
    tz-aware UTC ns, volume as float64 (crypto volumes are fractional, so float is
    the canonical; equity CSVs otherwise infer int64 and a store swap changes the
    frame). Pinned by the strategy-level equivalence test in
    test_strategy_golden_e2e.py; this is the unit-level statement."""
    sym = Symbol.parse("us.stock.AAPL")
    src = _sample_df()
    src["volume"] = [1000, 1100, 1200]  # int-inferred, like a committed equity CSV
    csv_store = CsvBarStore(root=tmp_path / "csv")
    duck = DuckDBStore(path=tmp_path / "d.duckdb")
    csv_store.write_bars(sym, "1d", src)
    duck.write_bars(sym, "1d", src)
    a, b = csv_store.read_bars(sym, "1d"), duck.read_bars(sym, "1d")
    pd.testing.assert_frame_equal(a, b)
    assert a["volume"].dtype == "float64"
    duck.close()


def test_duckdb_time_window(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = DuckDBStore(path=tmp_path / "t.duckdb")
    sym = Symbol.parse("us.stock.AAPL")
    store.write_bars(sym, "1d", _sample_df())
    df = store.read_bars(
        sym,
        "1d",
        start=datetime(2024, 1, 3, tzinfo=UTC),
    )
    assert len(df) == 2
    store.close()


def test_parquet_roundtrip(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = ParquetStore(root=tmp_path)
    sym = Symbol.parse("crypto.spot.BTC/USDT")
    store.write_bars(sym, "1d", _sample_df())
    df = store.read_bars(sym, "1d")
    assert len(df) == 3


def test_parquet_read_missing_returns_empty_schema(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = ParquetStore(root=tmp_path)
    sym = Symbol.parse("us.stock.AAPL")
    df = store.read_bars(sym, "1d")
    assert df.empty
    assert list(df.columns) == ["ts", "open", "high", "low", "close", "volume"]


def test_parquet_write_merges_and_dedups_on_ts(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = ParquetStore(root=tmp_path)
    sym = Symbol.parse("us.stock.AAPL")
    store.write_bars(sym, "1d", _sample_df())
    # overlapping ts keeps last close; new day appends
    idx = pd.date_range("2024-01-03", periods=3, freq="D", tz="UTC")
    update = pd.DataFrame(
        {
            "ts": idx,
            "open": [200.0, 201.0, 202.0],
            "high": [201.0, 202.0, 203.0],
            "low": [199.0, 200.0, 201.0],
            "close": [200.5, 201.5, 202.5],
            "volume": [2000.0, 2100.0, 2200.0],
        }
    )
    store.write_bars(sym, "1d", update)
    df = store.read_bars(sym, "1d")
    assert len(df) == 4  # 2024-01-02..05 (overlap on 03/04 deduped)
    # overlapping 01-03/01-04 kept from update (keep="last")
    by_ts = df.set_index("ts")["close"]
    assert by_ts.loc[pd.Timestamp("2024-01-03", tz="UTC")] == 200.5
    assert by_ts.loc[pd.Timestamp("2024-01-05", tz="UTC")] == 202.5


def test_csv_roundtrip_and_dedup(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = CsvBarStore(root=tmp_path)
    sym = Symbol.parse("us.stock.AAPL")
    n = store.write_bars(sym, "1d", _sample_df())
    assert n == 3
    df = store.read_bars(sym, "1d")
    assert len(df) == 3
    assert df["ts"].dt.tz is not None  # parsed back as tz-aware UTC
    assert df["close"].tolist() == [100.5, 101.5, 102.5]
    # append-only dedup on ts (idempotent re-write)
    store.write_bars(sym, "1d", _sample_df())
    assert len(store.read_bars(sym, "1d")) == 3


def test_csv_time_window_and_coverage(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = CsvBarStore(root=tmp_path)
    sym = Symbol.parse("us.stock.AAPL")
    assert store.coverage(sym, "1d") == (None, None)  # empty
    store.write_bars(sym, "1d", _sample_df())
    lo, hi = store.coverage(sym, "1d")
    assert lo == datetime(2024, 1, 2, tzinfo=UTC)
    assert hi == datetime(2024, 1, 4, tzinfo=UTC)
    windowed = store.read_bars(sym, "1d", start=datetime(2024, 1, 3, tzinfo=UTC))
    assert len(windowed) == 2


def _envelope_roundtrip(store) -> None:  # type: ignore[no-untyped-def]
    sym = Symbol.parse("us.stock.AAPL")
    # no record + no data → (None, None)
    assert store.fetched_envelope(sym, "1d") == (None, None)
    # falls back to data coverage when data exists but nothing recorded
    store.write_bars(sym, "1d", _sample_df())
    assert store.fetched_envelope(sym, "1d") == (
        datetime(2024, 1, 2, tzinfo=UTC),
        datetime(2024, 1, 4, tzinfo=UTC),
    )
    # record extends the envelope outward beyond the data span
    store.record_fetch(
        sym, "1d", datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 1, 31, tzinfo=UTC)
    )
    assert store.fetched_envelope(sym, "1d") == (
        datetime(2024, 1, 1, tzinfo=UTC),
        datetime(2024, 1, 31, tzinfo=UTC),
    )
    # a narrower record does not shrink it
    store.record_fetch(
        sym, "1d", datetime(2024, 1, 10, tzinfo=UTC), datetime(2024, 1, 20, tzinfo=UTC)
    )
    assert store.fetched_envelope(sym, "1d") == (
        datetime(2024, 1, 1, tzinfo=UTC),
        datetime(2024, 1, 31, tzinfo=UTC),
    )


def test_duckdb_fetch_envelope(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = DuckDBStore(path=tmp_path / "e.duckdb")
    _envelope_roundtrip(store)
    store.close()


def test_csv_fetch_envelope(tmp_path) -> None:  # type: ignore[no-untyped-def]
    _envelope_roundtrip(CsvBarStore(root=tmp_path))
