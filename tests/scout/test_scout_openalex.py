"""OpenAlex scout source — hermetic (httpx.MockTransport), no network."""

from __future__ import annotations

import httpx
import pytest

from quant.scout.models import OpenAlexWork
from quant.scout.sources import ScoutNetworkError, openalex_recent

_OPENALEX_JSON = {
    "results": [
        {
            "id": "https://openalex.org/W123",
            "doi": "https://doi.org/10.1234/example",
            "title": "  A Tradable Factor Premia Survey  ",
            "publication_date": "2026-06-01",
            "cited_by_count": 12,
            "authorships": [
                {"author": {"display_name": "Ada Quant"}},
                {"author": {"display_name": "Bob Alpha"}},
            ],
            "primary_location": {
                "source": {"display_name": "Journal of Fake Finance"},
                "landing_page_url": "https://example.org/paper",
            },
            "concepts": [
                {"display_name": "Asset pricing", "score": 0.9},
                {"display_name": "Momentum", "score": 0.4},
            ],
        },
        {
            "id": "https://openalex.org/W456",
            "doi": None,
            "title": None,
            "publication_date": "2026-05-01",
            "cited_by_count": 0,
            "authorships": [],
            "primary_location": None,
            "concepts": [],
        },
    ]
}


def _client() -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "api.openalex.org" in str(request.url)
        assert "filter=" in str(request.url) or "search=" in str(request.url)
        return httpx.Response(200, json=_OPENALEX_JSON)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_openalex_parse_normalizes_fields() -> None:
    works = openalex_recent(client=_client())
    assert len(works) == 2
    w = works[0]
    assert isinstance(w, OpenAlexWork)
    assert w.openalex_id == "W123"
    assert w.title == "A Tradable Factor Premia Survey"
    assert w.doi == "10.1234/example"
    assert w.authors == ("Ada Quant", "Bob Alpha")
    assert w.cited_by_count == 12
    assert w.publication_date == "2026-06-01"
    assert w.url == "https://example.org/paper"
    assert "Asset pricing" in w.concepts
    assert w.to_dict()["openalex_id"] == "W123"

    # Null-heavy second row still produces a usable record.
    w2 = works[1]
    assert w2.openalex_id == "W456"
    assert w2.title == ""
    assert w2.doi == ""
    assert w2.authors == ()
    assert w2.url == "https://openalex.org/W456"


def test_openalex_max_zero_short_circuits() -> None:
    assert openalex_recent(max_results=0) == []


def test_openalex_limit_truncates() -> None:
    works = openalex_recent(client=_client(), max_results=1)
    assert len(works) == 1
    assert works[0].openalex_id == "W123"


def test_openalex_http_error_names_host() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="down")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(ScoutNetworkError, match=r"api\.openalex\.org"):
        openalex_recent(client=client)
