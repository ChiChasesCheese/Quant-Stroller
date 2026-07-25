"""quant.data.raw.raw_news — fulltext + per-article sentiment (qs-7xa3.1).

Mirror of ``test_raw_events`` sentiments contract against synthetic EODHD news JSON
(``news/US/{code}.json``, schema in ``config/data_contracts/us_news.yaml``):
date/title/content/link/symbols/tags/sentiment{polarity,neg,neu,pos}. Pins UTC ``ts``,
link-dedup (last revision wins), sort, share-class fallback, missing→empty, window clip.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from quant.data.raw import raw_news


@pytest.fixture()
def news_root(tmp_path: Path) -> Path:
    base = tmp_path / "raw" / "eodhd" / "news" / "US"
    base.mkdir(parents=True)
    (base / "NEWSCO.json").write_text(
        json.dumps(
            [  # out of order + dupe link to test dedup+sort
                {
                    "date": "2023-03-02T15:00:00+00:00",
                    "title": "later title",
                    "content": "body-b",
                    "link": "https://ex/a",
                    "symbols": ["NEWSCO.US"],
                    "tags": ["earnings"],
                    "sentiment": {"polarity": 0.2, "neg": 0.1, "neu": 0.5, "pos": 0.4},
                },
                {
                    "date": "2023-03-01T12:00:00+00:00",
                    "title": "first",
                    "content": "body-a",
                    "link": "https://ex/b",
                    "symbols": ["NEWSCO.US"],
                    "tags": ["macro"],
                    "sentiment": {"polarity": -0.5, "neg": 0.6, "neu": 0.3, "pos": 0.1},
                },
                {
                    "date": "2023-03-02T16:00:00+00:00",
                    "title": "revised",
                    "content": "body-b-rev",
                    "link": "https://ex/a",  # same link → last wins
                    "symbols": ["NEWSCO.US", "PEER.US"],
                    "tags": ["earnings", "guidance"],
                    "sentiment": {"polarity": 0.9, "neg": 0.0, "neu": 0.1, "pos": 0.9},
                },
            ]
        )
    )
    # BRK-B archived with a dash; queried below with the dotted ticker
    (base / "BRK-B.json").write_text(
        json.dumps(
            [
                {
                    "date": "2024-01-02T10:00:00+00:00",
                    "title": "brk",
                    "content": "x",
                    "link": "https://ex/brk",
                    "symbols": ["BRK-B.US"],
                    "tags": [],
                    "sentiment": {"polarity": 0.0, "neg": 0.0, "neu": 1.0, "pos": 0.0},
                }
            ]
        )
    )
    return tmp_path


def test_news_reads_canonical_cols_deduped_sorted(news_root: Path) -> None:
    df = raw_news("NEWSCO", root=news_root)
    assert list(df.columns) == [
        "ts",
        "title",
        "content",
        "link",
        "symbols",
        "tags",
        "polarity",
        "neg",
        "neu",
        "pos",
    ]
    assert str(df["ts"].dt.tz) == "UTC"
    assert df["link"].tolist() == ["https://ex/b", "https://ex/a"]
    assert df["title"].tolist() == ["first", "revised"]
    assert df["content"].tolist() == ["body-a", "body-b-rev"]
    assert df["polarity"].tolist() == [-0.5, 0.9]
    assert df["pos"].tolist() == [0.1, 0.9]
    assert df.iloc[1]["symbols"] == ["NEWSCO.US", "PEER.US"]
    assert df.iloc[1]["tags"] == ["earnings", "guidance"]


def test_news_share_class_dot_falls_back_to_dash(news_root: Path) -> None:
    df = raw_news("BRK.B", root=news_root)
    assert not df.empty
    assert df["ts"].min().date().isoformat() == "2024-01-02"


def test_missing_symbol_returns_typed_empty(news_root: Path) -> None:
    df = raw_news("GHOST", root=news_root)
    assert df.empty and list(df.columns) == [
        "ts",
        "title",
        "content",
        "link",
        "symbols",
        "tags",
        "polarity",
        "neg",
        "neu",
        "pos",
    ]


def test_news_window_filter_accepts_str_dates(news_root: Path) -> None:
    df = raw_news("NEWSCO", root=news_root, start="2023-03-02")
    assert df["link"].tolist() == ["https://ex/a"]
