"""Scout source tests — no network: httpx.MockTransport serves canned payloads."""

from __future__ import annotations

import json

import httpx
import pytest
from click.testing import CliRunner

from quant.cli import cli
from quant.scout import ScoutNetworkError, arxiv_recent, github_search, scout

_ARXIV_ATOM = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/2506.01234v1</id>
    <updated>2026-06-20T00:00:00Z</updated>
    <published>2026-06-19T00:00:00Z</published>
    <title>Variance Risk Premium Timing
      Across Regimes</title>
    <summary>  We document a tradable variance risk premium signal.  </summary>
    <author><name>Jane Q. Researcher</name></author>
    <author><name>John Coauthor</name></author>
    <category term="q-fin.TR"/>
    <category term="q-fin.PM"/>
  </entry>
</feed>
"""

_GITHUB_JSON = {
    "items": [
        {
            "full_name": "octo/quant-alpha",
            "description": "A new alpha factor library",
            "html_url": "https://github.com/octo/quant-alpha",
            "stargazers_count": 1234,
            "pushed_at": "2026-06-22T12:00:00Z",
            "language": "Python",
            "topics": ["quant", "trading"],
        },
        {
            "full_name": "acme/no-desc",
            "description": None,
            "html_url": "https://github.com/acme/no-desc",
            "stargazers_count": 5,
            "pushed_at": "2026-06-01T00:00:00Z",
            "language": None,
        },
    ]
}


def _arxiv_client() -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "export.arxiv.org" in str(request.url)
        return httpx.Response(200, text=_ARXIV_ATOM)

    return httpx.Client(transport=httpx.MockTransport(handler))


def _github_client() -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "api.github.com" in str(request.url)
        return httpx.Response(200, json=_GITHUB_JSON)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_arxiv_parse() -> None:
    papers = arxiv_recent(client=_arxiv_client())
    assert len(papers) == 1
    p = papers[0]
    assert p.arxiv_id == "2506.01234v1"
    # whitespace inside the title/summary is collapsed
    assert p.title == "Variance Risk Premium Timing Across Regimes"
    assert p.summary == "We document a tradable variance risk premium signal."
    assert p.authors == ("Jane Q. Researcher", "John Coauthor")
    assert p.categories == ("q-fin.TR", "q-fin.PM")
    assert p.url == "http://arxiv.org/abs/2506.01234v1"
    assert p.to_dict()["arxiv_id"] == "2506.01234v1"


def test_arxiv_max_zero_short_circuits() -> None:
    # must not touch the network when nothing is requested
    assert arxiv_recent(max_results=0) == []


def test_github_parse_handles_nulls() -> None:
    repos = github_search(client=_github_client())
    assert len(repos) == 2
    assert repos[0].full_name == "octo/quant-alpha"
    assert repos[0].stars == 1234
    assert repos[0].topics == ("quant", "trading")
    # null description / language coerced to empty strings
    assert repos[1].description == ""
    assert repos[1].language == ""


def test_github_limit_truncates() -> None:
    repos = github_search(client=_github_client(), limit=1)
    assert len(repos) == 1


def test_scout_combines_sources() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "arxiv" in str(request.url):
            return httpx.Response(200, text=_ARXIV_ATOM)
        return httpx.Response(200, json=_GITHUB_JSON)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    result = scout(client=client)
    assert len(result.papers) == 1
    assert len(result.repos) == 2
    assert set(result.to_dict()) == {"papers", "repos"}


def test_scout_degrades_when_one_source_down() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "arxiv" in str(request.url):
            return httpx.Response(200, text=_ARXIV_ATOM)
        return httpx.Response(503, text="unavailable")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    result = scout(client=client)  # non-strict: github failure swallowed
    assert len(result.papers) == 1
    assert result.repos == []


def test_scout_strict_reraises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(ScoutNetworkError):
        scout(client=client, strict=True)


def test_network_error_names_host() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("blocked")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(ScoutNetworkError, match=r"export\.arxiv\.org"):
        arxiv_recent(client=client)


def test_http_error_status_surfaced() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, text="rate limited")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(ScoutNetworkError, match="429"):
        github_search(client=client)


def test_cli_scout_json(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # patch the source fns the CLI imports so no network is hit
    import quant.scout as scout_mod

    def fake_scout(**_: object) -> scout_mod.ScoutResult:
        from quant.scout.models import GitHubRepo

        return scout_mod.ScoutResult(
            papers=[], repos=[GitHubRepo("a/b", "d", "u", 1, "p", "Python")]
        )

    monkeypatch.setattr("quant.scout.scout", fake_scout)
    runner = CliRunner()
    res = runner.invoke(cli, ["scout", "--json"])
    assert res.exit_code == 0
    assert '"repos"' in res.output
    assert "a/b" in res.output


def test_cli_scout_harvest_include_video_records_triage_queue(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from quant.scout.models import VideoItem
    from quant.scout.triage import RawIdea

    def fake_harvest_video_ideas(**kwargs: object) -> list[RawIdea]:
        assert kwargs["date"] == "2026-07-17"
        assert kwargs["limit"] == 3
        return [
            RawIdea.from_video(
                VideoItem(
                    video_id="vid-cli",
                    title="Microcap liquidity edge from video",
                    url="https://youtu.be/vid-cli",
                    channel="QuantPy",
                    channel_id="UCquant",
                    duration_s=120,
                    view_count=10,
                    description="small-cap capacity idea",
                ),
                harvested_at=str(kwargs["date"]),
            )
        ]

    monkeypatch.setattr("quant.scout.video_pipeline.harvest_video_ideas", fake_harvest_video_ideas)

    runner = CliRunner()
    res = runner.invoke(
        cli,
        [
            "scout-harvest",
            "--date",
            "2026-07-17",
            "--arxiv-max",
            "0",
            "--github-limit",
            "0",
            "--include-video",
            "--video-limit",
            "3",
            "--root",
            str(tmp_path),
        ],
    )
    assert res.exit_code == 0, res.output
    assert "抓到 1 条" in res.output

    queue_res = runner.invoke(cli, ["triage-queue", "--root", str(tmp_path)])
    assert queue_res.exit_code == 0, queue_res.output
    queue = json.loads(queue_res.output)
    assert [row["source"] for row in queue] == ["video"]
    assert queue[0]["title"] == "Microcap liquidity edge from video"


# ------------------------------------------------------ github bridge (cloud path)
# In a cloud session the global search endpoint is blocked by the egress proxy; the bridge
# feeds repos prefetched via MCP/gh/PAT into the same digest.


def test_github_repos_from_payload_rest_shape() -> None:
    from quant.scout import github_repos_from_payload

    repos = github_repos_from_payload(_GITHUB_JSON)
    assert [r.full_name for r in repos] == ["octo/quant-alpha", "acme/no-desc"]
    assert repos[0].stars == 1234


def test_github_repos_from_payload_mcp_updated_at_fallback() -> None:
    from quant.scout import github_repos_from_payload

    # GitHub MCP's minimal output carries only updated_at (no pushed_at) -- should fall back to it for the date
    mcp_like = [
        {
            "full_name": "mcp/found-repo",
            "description": "discovered via MCP search",
            "html_url": "https://github.com/mcp/found-repo",
            "stargazers_count": 42,
            "updated_at": "2026-07-11T00:00:00Z",
            "language": "Python",
            "topics": ["alpha"],
        }
    ]
    repos = github_repos_from_payload(mcp_like)  # bare list also accepted
    assert len(repos) == 1
    assert repos[0].pushed_at == "2026-07-11T00:00:00Z"


def test_cli_insights_github_json_bridges_repos(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import json

    from quant.scout.models import ArxivPaper

    # arXiv still goes live -- patch it out, and assert the GitHub side comes from --github-json
    # rather than api.github.com
    def fake_arxiv(*_a: object, **_k: object) -> list[ArxivPaper]:
        return []

    monkeypatch.setattr("quant.scout.arxiv_recent", fake_arxiv)

    gh_file = tmp_path / "gh.json"
    gh_file.write_text(
        json.dumps(
            {
                "items": [
                    {
                        "full_name": "octo/microcap-scanner",
                        "description": "illiquid small-cap universe screener",
                        "html_url": "https://github.com/octo/microcap-scanner",
                        "stargazers_count": 7,
                        "updated_at": "2026-07-11T00:00:00Z",
                    }
                ]
            }
        )
    )
    out = tmp_path / "insights"
    runner = CliRunner()
    res = runner.invoke(
        cli,
        ["insights", "--date", "2026-07-11", "--github-json", str(gh_file), "--root", str(out)],
    )
    assert res.exit_code == 0, res.output

    from quant.scout.insights import load_insights

    df = load_insights(root=out)
    assert set(df["origin"]) == {"auto:github"}
    assert "octo/microcap-scanner" in set(df["title"])
    # "illiquid small-cap" 命中容量角落(tier1)
    assert int(df[df["title"] == "octo/microcap-scanner"]["tier"].iloc[0]) == 1


def test_github_token_prefers_real_over_proxy_placeholder(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from quant.scout.sources import _github_token

    # In a cloud session GITHUB_TOKEN is an App-integration proxy placeholder -- sending it to the
    # global search would 403, so treat it as no token
    monkeypatch.setenv("GITHUB_TOKEN", "proxy-abc123")
    monkeypatch.delenv("GH_TOKEN", raising=False)
    assert _github_token() is None

    # A real PAT (GH_TOKEN takes priority) bypasses App-scoping -- set it in the environment to
    # search site-wide
    monkeypatch.setenv("GH_TOKEN", "ghp_realpersonalaccesstoken")
    assert _github_token() == "ghp_realpersonalaccesstoken"

    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_only_github_token")
    assert _github_token() == "ghp_only_github_token"
