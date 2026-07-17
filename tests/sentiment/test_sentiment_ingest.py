"""load_sentiment: cache-first incremental load, mirroring load_macro. No network."""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd

from quant.data.sentiment.base import SentimentSource, empty_series
from quant.data.sentiment.ingest import load_sentiment, sentiment_panel
from quant.data.sentiment.store import SentimentStore


class _CountingSource(SentimentSource):
    """Returns one row per day in [start, end] and counts fetch calls."""

    def __init__(self) -> None:
        self.name = "counting"
        self.calls: list[tuple[str, str]] = []

    def fetch(self, series_ids: list[str], start: datetime, end: datetime) -> pd.DataFrame:
        self.calls.append((start.date().isoformat(), end.date().isoformat()))
        dates = pd.date_range(start, end, freq="D", tz="UTC")
        frames = [
            pd.DataFrame({"series_id": sid, "date": dates, "value": range(len(dates))})
            for sid in series_ids
        ]
        return pd.concat(frames).reset_index(drop=True) if frames else empty_series()


_S = datetime(2024, 1, 1, tzinfo=UTC)
_E = datetime(2024, 1, 31, tzinfo=UTC)


def test_first_call_fetches_and_returns(tmp_path) -> None:  # type: ignore[no-untyped-def]
    src = _CountingSource()
    df = load_sentiment(["CRYPTO_FNG"], _S, _E, source=src, store=SentimentStore(root=tmp_path))
    assert not df.empty
    assert len(src.calls) == 1


def test_second_call_same_range_is_cache_hit(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = SentimentStore(root=tmp_path)
    src = _CountingSource()
    load_sentiment(["CRYPTO_FNG"], _S, _E, source=src, store=store)
    load_sentiment(["CRYPTO_FNG"], _S, _E, source=src, store=store)
    assert len(src.calls) == 1  # second call hit cache, no fetch


def test_extending_end_fetches_only_tail(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = SentimentStore(root=tmp_path)
    src = _CountingSource()
    load_sentiment(["CRYPTO_FNG"], _S, _E, source=src, store=store)
    later = datetime(2024, 2, 29, tzinfo=UTC)
    load_sentiment(["CRYPTO_FNG"], _S, later, source=src, store=store)
    assert len(src.calls) == 2
    assert src.calls[1][0] >= "2024-01-31"  # tail gap only


def test_panel_pivots_wide(tmp_path) -> None:  # type: ignore[no-untyped-def]
    src = _CountingSource()
    wide = sentiment_panel(
        ["CRYPTO_FNG", "FNG_EQUITY"], _S, _E, source=src, store=SentimentStore(root=tmp_path)
    )
    assert list(wide.columns) == ["CRYPTO_FNG", "FNG_EQUITY"]
    assert wide.index.tz is not None
