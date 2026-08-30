"""SentimentStore: git-friendly per-series CSV, append+dedup, envelope tracking.

Mirrors ``test_macro_store.py`` - the two stores share mechanics by design."""

from __future__ import annotations

import pandas as pd

from quant.data.sentiment.sources.alt_me_fng_src import SENTIMENT_COLS
from quant.data.sentiment.store import SentimentStore


def _long(series_id: str, dates: list[str], values: list[float]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "series_id": series_id,
            "date": pd.to_datetime(dates, utc=True),
            "value": values,
        }
    )[SENTIMENT_COLS]


def test_write_read_roundtrip(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = SentimentStore(root=tmp_path)
    store.write(_long("CRYPTO_FNG", ["2024-06-03", "2024-06-04"], [11.0, 15.0]))
    df = store.read(["CRYPTO_FNG"])
    assert list(df.columns) == SENTIMENT_COLS
    assert df["value"].tolist() == [11.0, 15.0]
    assert df["date"].dt.tz is not None


def test_write_is_idempotent_dedup_on_date(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = SentimentStore(root=tmp_path)
    store.write(_long("CRYPTO_FNG", ["2024-06-03", "2024-06-04"], [11.0, 15.0]))
    store.write(_long("CRYPTO_FNG", ["2024-06-04", "2024-06-05"], [16.0, 20.0]))  # 06-04 re-stated
    df = store.read(["CRYPTO_FNG"])
    assert df["date"].dt.date.astype(str).tolist() == ["2024-06-03", "2024-06-04", "2024-06-05"]
    assert df.set_index("date")["value"].iloc[1] == 16.0  # last write wins


def test_read_filters_series_and_range(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = SentimentStore(root=tmp_path)
    store.write(_long("CRYPTO_FNG", ["2024-06-03", "2024-06-04", "2024-06-05"], [10.0, 20.0, 30.0]))
    store.write(_long("FNG_EQUITY", ["2024-06-03"], [50.0]))
    df = store.read(
        ["CRYPTO_FNG"],
        start=pd.Timestamp("2024-06-04", tz="UTC"),
        end=pd.Timestamp("2024-06-05", tz="UTC"),
    )
    assert df["series_id"].unique().tolist() == ["CRYPTO_FNG"]
    assert df["value"].tolist() == [20.0, 30.0]


def test_coverage_and_envelope(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = SentimentStore(root=tmp_path)
    assert store.coverage("CRYPTO_FNG") == (None, None)
    assert store.fetched_envelope("CRYPTO_FNG") == (None, None)
    store.write(_long("CRYPTO_FNG", ["2024-06-03", "2024-06-05"], [10.0, 30.0]))
    assert store.coverage("CRYPTO_FNG") == (
        pd.Timestamp("2024-06-03", tz="UTC"),
        pd.Timestamp("2024-06-05", tz="UTC"),
    )
    store.record_fetch(
        "CRYPTO_FNG", pd.Timestamp("2024-01-01", tz="UTC"), pd.Timestamp("2024-06-30", tz="UTC")
    )
    assert store.fetched_envelope("CRYPTO_FNG") == (
        pd.Timestamp("2024-01-01", tz="UTC"),
        pd.Timestamp("2024-06-30", tz="UTC"),
    )


def test_read_missing_series_empty(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = SentimentStore(root=tmp_path)
    df = store.read(["NOPE"])
    assert df.empty
    assert list(df.columns) == SENTIMENT_COLS
