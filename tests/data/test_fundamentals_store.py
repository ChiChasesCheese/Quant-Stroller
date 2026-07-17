from __future__ import annotations

import pandas as pd

from quant.data.fundamentals.store import FundamentalStore


def _rec(ticker, concept, end, filed, val) -> dict:  # type: ignore[no-untyped-def]
    return {
        "ticker": ticker,
        "cik": "0000000001",
        "concept": concept,
        "period_start": pd.NaT,
        "period_end": pd.Timestamp(end, tz="UTC"),
        "filed_date": pd.Timestamp(filed, tz="UTC"),
        "value": float(val),
        "form": "10-Q",
        "unit": "USD",
    }


def test_write_read_roundtrip_and_dedup(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = FundamentalStore(root=tmp_path)
    df = pd.DataFrame([_rec("AAA", "Assets", "2024-03-31", "2024-05-01", 110)])
    assert store.write(df) == 1
    store.write(df)  # idempotent on (ticker, concept, period_end, filed_date)
    out = store.read()
    assert len(out) == 1
    assert out["value"].iloc[0] == 110.0


def test_first_write_dedups_within_batch(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # same natural key from two forms filed the same day (8-K + 10-Q) — must collapse
    store = FundamentalStore(root=tmp_path)
    batch = pd.DataFrame(
        [
            _rec("AAA", "Assets", "2024-03-31", "2024-05-01", 110),
            _rec("AAA", "Assets", "2024-03-31", "2024-05-01", 110),
        ]
    )
    store.write(batch)
    assert len(store.read()) == 1  # deduped on first write, not just on merge


def test_read_filters_and_latest_filed(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = FundamentalStore(root=tmp_path)
    store.write(
        pd.DataFrame(
            [
                _rec("AAA", "Assets", "2024-03-31", "2024-05-01", 110),
                _rec("BBB", "Assets", "2024-03-31", "2024-06-01", 200),
            ]
        )
    )
    assert set(store.read(tickers=["AAA"])["ticker"]) == {"AAA"}
    assert str(store.latest_filed())[:10] == "2024-06-01"


def test_empty_store(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = FundamentalStore(root=tmp_path)
    assert store.read().empty
    assert store.latest_filed() is None
