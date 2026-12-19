"""Real-time idea-sourcing fetchers for the strategy scout.

These hit live external services so an agent can pull *fresh* research/repo
activity on demand, instead of a cron job pushing into a static inbox:

    from quant.scout import arxiv_recent, github_search, scout

    papers = arxiv_recent()                       # latest q-fin preprints
    repos = github_search("quant trading strategy")
    result = scout()                              # both, one call

Network note
------------
arXiv lives at ``export.arxiv.org`` and GitHub at ``api.github.com`` — neither
is ``raw.githubusercontent.com``. In a locked-down sandbox whose allowlist only
permits ``raw.githubusercontent.com`` these calls will fail; the functions raise
:class:`ScoutNetworkError` with a clear message naming the host to allowlist,
rather than hanging or surfacing a raw socket error.

Every fetcher accepts an optional ``client`` so tests can inject an
``httpx.MockTransport`` and run without touching the network.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from xml.etree import ElementTree as ET

import httpx
from loguru import logger

from quant.scout.models import ArxivPaper, GitHubRepo

DEFAULT_ARXIV_CATEGORIES: tuple[str, ...] = ("q-fin.TR", "q-fin.PM", "q-fin.ST")
DEFAULT_GITHUB_QUERY = "quantitative trading strategy alpha factor"
_ARXIV_API = "https://export.arxiv.org/api/query"
_GITHUB_API = "https://api.github.com/search/repositories"
_USER_AGENT = "quant-scout/1.0 (+https://github.com/ChiChasesCheese/Quant-Stroller)"
_TIMEOUT = 20.0

_ATOM = "{http://www.w3.org/2005/Atom}"


class ScoutNetworkError(RuntimeError):
    """Raised when a scout source is unreachable (often a sandbox allowlist gap)."""


def _client(client: httpx.Client | None) -> tuple[httpx.Client, bool]:
    """Return (client, owned). ``owned`` clients are closed by the caller."""
    if client is not None:
        return client, False
    return httpx.Client(timeout=_TIMEOUT, headers={"User-Agent": _USER_AGENT}), True


def _get(client: httpx.Client, url: str, *, params: dict[str, Any], host: str) -> httpx.Response:
    try:
        resp = client.get(url, params=params)
    except httpx.HTTPError as exc:  # connect/timeout/transport — usually allowlist
        raise ScoutNetworkError(
            f"could not reach {host}: {exc}. If running in a restricted sandbox, "
            f"add '{host}' to the network allowlist."
        ) from exc
    if resp.status_code >= 400:
        raise ScoutNetworkError(f"{host} returned HTTP {resp.status_code}: {resp.text[:200]}")
    return resp


def arxiv_recent(
    categories: Sequence[str] = DEFAULT_ARXIV_CATEGORIES,
    *,
    max_results: int = 30,
    client: httpx.Client | None = None,
) -> list[ArxivPaper]:
    """Most recently submitted arXiv preprints in the given categories.

    Defaults to the quantitative-finance trading / portfolio / statistics
    categories, newest first.
    """
    if max_results <= 0:
        return []
    query = " OR ".join(f"cat:{c}" for c in categories)
    params = {
        "search_query": query,
        "sortBy": "submittedDate",
        "sortOrder": "descending",
        "max_results": max_results,
    }
    cli, owned = _client(client)
    try:
        resp = _get(cli, _ARXIV_API, params=params, host="export.arxiv.org")
        return _parse_arxiv_atom(resp.text)
    finally:
        if owned:
            cli.close()


def _parse_arxiv_atom(xml_text: str) -> list[ArxivPaper]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ScoutNetworkError(f"malformed arXiv Atom response: {exc}") from exc
    papers: list[ArxivPaper] = []
    for entry in root.findall(f"{_ATOM}entry"):
        authors = tuple(
            (name.text or "").strip()
            for a in entry.findall(f"{_ATOM}author")
            if (name := a.find(f"{_ATOM}name")) is not None
        )
        categories = tuple(
            term for c in entry.findall(f"{_ATOM}category") if (term := c.get("term")) is not None
        )
        url = (_findtext(entry, "id")).strip()
        papers.append(
            ArxivPaper(
                arxiv_id=url.rsplit("/", 1)[-1],
                title=_clean(_findtext(entry, "title")),
                summary=_clean(_findtext(entry, "summary")),
                authors=authors,
                categories=categories,
                published=_findtext(entry, "published").strip(),
                updated=_findtext(entry, "updated").strip(),
                url=url,
            )
        )
    return papers


def _github_token() -> str | None:
    """Resolve a *real* GitHub token for search auth, or None.

    Prefers ``GH_TOKEN`` then ``GITHUB_TOKEN``, but **ignores the cloud proxy
    placeholder** (a value starting ``proxy-``) so a bearer that is guaranteed to
    403 is never sent. Locally a real token lifts the unauthenticated rate limit.

    NOTE this does **not** unblock global search in a Claude-Code cloud session.
    A dedicated GitHub integration proxy intercepts *all* container traffic to
    ``api.github.com`` and re-authenticates against the session's configured
    repos, ignoring whatever bearer you send — empirically a real ``ghp_…`` PAT
    still 403s on ``/search/repositories`` (2026-07-11 test). The only cloud
    route to global search is the GitHub MCP tool (routed via Anthropic's
    servers, interactive sessions only) fed through
    :func:`github_repos_from_payload`. See ``docs/changelog.md`` (2026-07-11
    GitHub scout in the cloud: the MCP bridge is the only way out).
    """
    for var in ("GH_TOKEN", "GITHUB_TOKEN"):
        val = os.environ.get(var, "")
        if val and not val.startswith("proxy-"):
            return val
    return None


def github_search(
    query: str = DEFAULT_GITHUB_QUERY,
    *,
    sort: str = "updated",
    order: str = "desc",
    limit: int = 20,
    client: httpx.Client | None = None,
) -> list[GitHubRepo]:
    """Search GitHub repositories, newest activity first by default.

    Picks up a real ``GH_TOKEN`` / ``GITHUB_TOKEN`` (see :func:`_github_token`)
    to authenticate — required for the global endpoint in a cloud session, and a
    rate-limit lift locally. Works unauthenticated where the endpoint allows it.
    """
    if limit <= 0:
        return []
    params = {"q": query, "sort": sort, "order": order, "per_page": min(limit, 100)}
    headers = {"Accept": "application/vnd.github+json"}
    token = _github_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    cli, owned = _client(client)
    try:
        # merge the per-request github header onto whatever the client carries
        resp = _get_with_headers(cli, _GITHUB_API, params=params, headers=headers)
        return _parse_github(resp.json(), limit=limit)
    finally:
        if owned:
            cli.close()


def _get_with_headers(
    client: httpx.Client, url: str, *, params: dict[str, Any], headers: dict[str, str]
) -> httpx.Response:
    try:
        resp = client.get(url, params=params, headers=headers)
    except httpx.HTTPError as exc:
        raise ScoutNetworkError(
            f"could not reach api.github.com: {exc}. If running in a restricted "
            f"sandbox, add 'api.github.com' to the network allowlist."
        ) from exc
    if resp.status_code >= 400:
        raise ScoutNetworkError(
            f"api.github.com returned HTTP {resp.status_code}: {resp.text[:200]}"
        )
    return resp


def _parse_github(payload: dict[str, Any], *, limit: int) -> list[GitHubRepo]:
    items = payload.get("items", [])
    repos: list[GitHubRepo] = []
    for item in items[:limit]:
        repos.append(
            GitHubRepo(
                full_name=item.get("full_name", ""),
                description=item.get("description") or "",
                url=item.get("html_url", ""),
                stars=int(item.get("stargazers_count", 0)),
                # REST search returns pushed_at; the GitHub MCP tool's minimal
                # output only carries updated_at — accept either so both feed
                # the same GitHubRepo shape.
                pushed_at=item.get("pushed_at") or item.get("updated_at") or "",
                language=item.get("language") or "",
                topics=tuple(item.get("topics", []) or ()),
            )
        )
    return repos


def github_repos_from_payload(
    payload: dict[str, Any] | list[dict[str, Any]], *, limit: int = 100
) -> list[GitHubRepo]:
    """Build :class:`GitHubRepo`\\ s from an **already-fetched** search payload.

    In a cloud session the egress proxy blocks the global ``/search/repositories``
    endpoint (sessions are bound to their configured repos), so :func:`github_search`
    can't reach it — but the digest downstream doesn't care *where* the repos came
    from. A caller that has cross-repo GitHub access by another route (the GitHub
    MCP ``search_repositories`` tool in a cloud agent session, the ``gh`` CLI, or a
    real PAT that isn't proxy-scoped) can fetch the results itself and pass them
    here to feed the exact same :func:`quant.scout.insights.daily_digest` pipeline.

    Accepts the REST search shape (``{"items": [...]}``), the GitHub MCP tool's
    return (also ``{"items": [...]}``), or a bare ``list`` of repo dicts.
    """
    wrapped = {"items": payload} if isinstance(payload, list) else payload
    return _parse_github(wrapped, limit=limit)


@dataclass(frozen=True, slots=True)
class ScoutResult:
    """Combined output of :func:`scout`."""

    papers: list[ArxivPaper]
    repos: list[GitHubRepo]

    def to_dict(self) -> dict[str, Any]:
        return {
            "papers": [p.to_dict() for p in self.papers],
            "repos": [r.to_dict() for r in self.repos],
        }


def scout(
    *,
    arxiv_categories: Sequence[str] = DEFAULT_ARXIV_CATEGORIES,
    arxiv_max: int = 30,
    github_query: str = DEFAULT_GITHUB_QUERY,
    github_limit: int = 20,
    client: httpx.Client | None = None,
    strict: bool = False,
) -> ScoutResult:
    """Pull both sources in one call.

    By default a failure in one source (e.g. one host not allowlisted) is logged
    and that list comes back empty so the other source still returns. Set
    ``strict=True`` to re-raise instead.
    """
    cli, owned = _client(client)
    try:
        papers: list[ArxivPaper] = []
        repos: list[GitHubRepo] = []
        try:
            papers = arxiv_recent(arxiv_categories, max_results=arxiv_max, client=cli)
        except ScoutNetworkError as exc:
            if strict:
                raise
            logger.warning("scout: arxiv source unavailable: {}", exc)
        try:
            repos = github_search(github_query, limit=github_limit, client=cli)
        except ScoutNetworkError as exc:
            if strict:
                raise
            logger.warning("scout: github source unavailable: {}", exc)
        return ScoutResult(papers=papers, repos=repos)
    finally:
        if owned:
            cli.close()


def _findtext(entry: ET.Element, tag: str) -> str:
    el = entry.find(f"{_ATOM}{tag}")
    return el.text or "" if el is not None else ""


def _clean(text: str) -> str:
    return " ".join(text.split())
