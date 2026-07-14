"""quant.scout — real-time strategy idea sourcing.

A small, agent-callable module that fetches fresh quant-research signal
on demand (arXiv q-fin preprints, GitHub repo activity, YouTube video
content) rather than relying on a scheduled job pushing into a static file.

    from quant.scout import scout, arxiv_recent, github_search
    result = scout()              # arXiv + GitHub, one call
    result.to_dict()              # JSON-ready

    from quant.scout import channel_videos, video_transcript
    videos = channel_videos("@QuantPy")           # metadata only, no download
    tr = video_transcript(videos[0].video_id)     # subtitle/CC text

Also exposed as ``quant scout`` / ``quant scout-video`` on the CLI. The video
fetchers need the optional ``[video]`` extra (yt-dlp + youtube-transcript-api).
"""

from quant.scout.douyin import DouyinClient, douyin_transcript
from quant.scout.models import (
    ArxivPaper,
    DouyinVideo,
    GitHubRepo,
    SocialPost,
    VideoItem,
    VideoTranscript,
)
from quant.scout.social import download_images, fetch_post, fetch_x_post, fetch_xhs_note
from quant.scout.sources import (
    DEFAULT_ARXIV_CATEGORIES,
    DEFAULT_GITHUB_QUERY,
    ScoutNetworkError,
    ScoutResult,
    arxiv_recent,
    github_repos_from_payload,
    github_search,
    scout,
)
from quant.scout.video import (
    DEFAULT_TRANSCRIPT_LANGUAGES,
    ScoutDependencyError,
    TranscriptUnavailableError,
    channel_videos,
    search_videos,
    video_transcript,
)

__all__ = [
    "DEFAULT_ARXIV_CATEGORIES",
    "DEFAULT_GITHUB_QUERY",
    "DEFAULT_TRANSCRIPT_LANGUAGES",
    "ArxivPaper",
    "DouyinClient",
    "DouyinVideo",
    "GitHubRepo",
    "ScoutDependencyError",
    "ScoutNetworkError",
    "ScoutResult",
    "SocialPost",
    "TranscriptUnavailableError",
    "VideoItem",
    "VideoTranscript",
    "arxiv_recent",
    "channel_videos",
    "douyin_transcript",
    "download_images",
    "fetch_post",
    "fetch_x_post",
    "fetch_xhs_note",
    "github_repos_from_payload",
    "github_search",
    "scout",
    "search_videos",
    "video_transcript",
]
