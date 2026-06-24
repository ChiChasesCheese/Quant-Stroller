"""quant.scout — real-time strategy idea sourcing.

A small, agent-callable module that fetches fresh quant-research signal
on demand (arXiv q-fin preprints, GitHub repo activity) rather than relying
on a scheduled job pushing into a static file.

    from quant.scout import scout, arxiv_recent, github_search
    result = scout()              # both sources, one call
    result.to_dict()              # JSON-ready

Also exposed as ``quant scout`` on the CLI.
"""

from quant.scout.models import ArxivPaper, GitHubRepo
from quant.scout.sources import (
    DEFAULT_ARXIV_CATEGORIES,
    DEFAULT_GITHUB_QUERY,
    ScoutNetworkError,
    ScoutResult,
    arxiv_recent,
    github_search,
    scout,
)

__all__ = [
    "DEFAULT_ARXIV_CATEGORIES",
    "DEFAULT_GITHUB_QUERY",
    "ArxivPaper",
    "GitHubRepo",
    "ScoutNetworkError",
    "ScoutResult",
    "arxiv_recent",
    "github_search",
    "scout",
]
