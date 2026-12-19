"""Social-post scout: login-free scraping of Xiaohongshu notes + X (Twitter) tweets.

Feasibility (measured 2026-07-13, details in the PR description):

* **Xiaohongshu**: opening a note directly in a desktop browser hits a login wall, but fetching a
  share link directly with a **mobile UA** (``xhslink.com`` / ``xhslink.cn`` short links or
  ``xiaohongshu.com/discovery/item/...``) makes the server SSR the full note into
  ``window.__INITIAL_STATE__`` — title / body / all image URLs / comments are there, with no
  login and no signature needed. The ``xsec_token`` in a share short link is an access
  credential and **must be kept verbatim**.
* **X**: the official page needs login + JS, but fxtwitter's public JSON API
  (``api.fxtwitter.com/status/<id>``) returns the full tweet text + media without auth.
  Limitation: the body of an X long-form article (``x.com/i/article/...``) is not in the tweet
  payload, so only the link and metadata can be obtained.

The key information of an image-text note is often only in the images (screenshot long posts /
tables), so this module has **no built-in OCR**: :func:`download_images` writes the images to
disk, and distilling from the images is the agent's job (Claude reads them visually; the same
division of labour as the video scout's "transcription belongs to the module, distillation to
the agent", see research/video_scout/README.md).

Every fetcher accepts a ``client=`` injection; tests use ``httpx.MockTransport`` with zero network.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from quant.scout.models import SocialPost
from quant.scout.sources import ScoutNetworkError

_TIMEOUT = 30.0
# The mobile UA is the switch for Xiaohongshu's login-free SSR — a desktop UA gets a 302 to /login.
_XHS_MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)
_FX_API = "https://api.fxtwitter.com/status"
# The iOS share button now sends xhslink.cn short links (older versions / Android still use .com)
# — both TLDs must be recognised, otherwise a link copied straight from the app hits "unsupported social post host".
_XHS_HOSTS = (
    "xhslink.com",
    "xhslink.cn",
    "www.xhslink.com",
    "www.xhslink.cn",
    "xiaohongshu.com",
    "www.xiaohongshu.com",
)
_X_HOSTS = ("x.com", "twitter.com", "www.x.com", "www.twitter.com", "mobile.twitter.com")

_STATE_RE = re.compile(r"window\.__INITIAL_STATE__\s*=\s*(.*?)</script>", re.S)


def _client(client: httpx.Client | None, **kwargs: Any) -> tuple[httpx.Client, bool]:
    if client is not None:
        return client, False
    return httpx.Client(timeout=_TIMEOUT, **kwargs), True


def parse_xhs_html(html: str, *, url: str) -> SocialPost:
    """Parse a xiaohongshu note page's SSR state into a :class:`SocialPost`.

    Raises :class:`ScoutNetworkError` when the page is a login wall (desktop UA
    or an expired/absent ``xsec_token``) instead of returning an empty post.
    """
    m = _STATE_RE.search(html)
    note: dict[str, Any] = {}
    state: dict[str, Any] = {}
    if m:
        # XHS emits literal `undefined` inside the JSON blob — normalise to null.
        raw = m.group(1).strip().replace("undefined", "null")
        try:
            state = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ScoutNetworkError(f"unparseable xiaohongshu SSR state: {exc}") from exc
        note = ((state.get("noteData") or {}).get("data") or {}).get("noteData") or {}
        if not note:  # logged-in desktop shape (explore page)
            detail_map = (state.get("note") or {}).get("noteDetailMap") or {}
            for entry in detail_map.values():
                note = entry.get("note") or {}
                if note:
                    break
    if not note:
        raise ScoutNetworkError(
            "xiaohongshu note content not found — likely a login wall. Fetch with a "
            "mobile User-Agent and keep the share link's xsec_token query param."
        )
    user = note.get("user") or {}
    interact = note.get("interactInfo") or {}
    images = tuple(
        str(img.get("urlDefault") or img.get("url") or "")
        for img in note.get("imageList") or []
        if img.get("urlDefault") or img.get("url")
    )
    tags = tuple(str(t["name"]) for t in note.get("tagList") or [] if t.get("name"))
    comment_data = ((state.get("noteData") or {}).get("data") or {}).get("commentData") or {}
    comments = tuple(
        f"{(c.get('user') or {}).get('nickname', '')}: {c.get('content', '')}"
        for c in comment_data.get("comments") or []
    )
    return SocialPost(
        platform="xhs",
        post_id=str(note.get("noteId") or ""),
        url=url,
        title=str(note.get("title") or ""),
        text=str(note.get("desc") or ""),
        author=str(user.get("nickName") or user.get("nickname") or ""),
        images=images,
        tags=tags,
        comments=comments,
        created_at=str(note.get("time") or ""),
        like_count=_to_int(interact.get("likedCount")),
        comment_count=_to_int(interact.get("commentCount")),
        share_count=_to_int(interact.get("shareCount")),
    )


def fetch_xhs_note(url: str, *, client: httpx.Client | None = None) -> SocialPost:
    """Fetch one xiaohongshu note from a share link (short link or full note URL)."""
    cli, owned = _client(client)
    try:
        try:
            resp = cli.get(url, headers={"User-Agent": _XHS_MOBILE_UA}, follow_redirects=True)
        except httpx.HTTPError as exc:
            raise ScoutNetworkError(
                f"could not reach xiaohongshu: {exc}. If running in a restricted "
                "sandbox, add 'xhslink.com', 'xhslink.cn' and 'www.xiaohongshu.com' "
                "to the allowlist."
            ) from exc
        if resp.status_code >= 400:
            raise ScoutNetworkError(f"xiaohongshu returned HTTP {resp.status_code}")
        return parse_xhs_html(resp.text, url=str(resp.url))
    finally:
        if owned:
            cli.close()


def parse_fx_payload(payload: dict[str, Any]) -> SocialPost:
    """Map one fxtwitter ``/status/<id>`` JSON payload to a :class:`SocialPost`."""
    tweet = payload.get("tweet") or {}
    if not tweet:
        raise ScoutNetworkError(f"fxtwitter payload has no tweet: {str(payload)[:200]}")
    author = tweet.get("author") or {}
    photos = (tweet.get("media") or {}).get("photos") or []
    name = str(author.get("name") or "")
    screen = str(author.get("screen_name") or "")
    # X articles carry no text, only the t.co link in raw_text — surface that.
    text = str(tweet.get("text") or (tweet.get("raw_text") or {}).get("text") or "")
    return SocialPost(
        platform="x",
        post_id=str(tweet.get("id") or ""),
        url=str(tweet.get("url") or ""),
        title="",
        text=text,
        author=f"{name} (@{screen})" if screen else name,
        images=tuple(str(p["url"]) for p in photos if p.get("url")),
        created_at=str(tweet.get("created_at") or ""),
        like_count=_to_int(tweet.get("likes")),
        comment_count=_to_int(tweet.get("replies")),
        share_count=_to_int(tweet.get("retweets")),
    )


def fetch_x_post(url_or_id: str, *, client: httpx.Client | None = None) -> SocialPost:
    """Fetch one X post via fxtwitter's no-auth JSON API.

    The body of an X long-form article (``x.com/i/article/...``) is not in the tweet payload —
    for such tweets only the link and metadata can be obtained; the long text itself needs a
    logged-in session (the browser route).
    """
    m = re.search(r"/status(?:es)?/(\d+)", url_or_id)
    status_id = m.group(1) if m else url_or_id.strip()
    if not status_id.isdigit():
        raise ValueError(f"cannot extract a status id from {url_or_id!r}")
    cli, owned = _client(client)
    try:
        try:
            # fxtwitter 403s python-httpx's default User-Agent — send a browser-like one.
            resp = cli.get(f"{_FX_API}/{status_id}", headers={"User-Agent": _XHS_MOBILE_UA})
        except httpx.HTTPError as exc:
            raise ScoutNetworkError(
                f"could not reach api.fxtwitter.com: {exc}. If running in a "
                "restricted sandbox, add 'api.fxtwitter.com' to the allowlist."
            ) from exc
        if resp.status_code >= 400:
            raise ScoutNetworkError(f"api.fxtwitter.com returned HTTP {resp.status_code}")
        return parse_fx_payload(dict(resp.json()))
    finally:
        if owned:
            cli.close()


def fetch_post(url: str, *, client: httpx.Client | None = None) -> SocialPost:
    """Fetch a social post by URL, dispatching on the domain (xhs / x)."""
    host = (urlparse(url).hostname or "").lower()
    if host in _XHS_HOSTS:
        return fetch_xhs_note(url, client=client)
    if host in _X_HOSTS:
        return fetch_x_post(url, client=client)
    raise ValueError(f"unsupported social post host: {host!r} (xhs / x.com only)")


def download_images(
    post: SocialPost, dest: Path | str, *, client: httpx.Client | None = None
) -> list[Path]:
    """Download a post's images to ``dest`` for agent vision reading.

    Returns the written paths (``<platform>_<post_id>_<nn>.jpg``). The Xiaohongshu CDN
    needs a Referer to let requests through reliably.
    """
    dest_dir = Path(dest)
    dest_dir.mkdir(parents=True, exist_ok=True)
    referer = "https://www.xiaohongshu.com/" if post.platform == "xhs" else post.url
    cli, owned = _client(client)
    paths: list[Path] = []
    try:
        for i, img_url in enumerate(post.images):
            try:
                resp = cli.get(
                    img_url,
                    headers={"User-Agent": _XHS_MOBILE_UA, "Referer": referer},
                    follow_redirects=True,
                )
            except httpx.HTTPError as exc:
                raise ScoutNetworkError(f"image fetch failed for {img_url}: {exc}") from exc
            if resp.status_code >= 400:
                raise ScoutNetworkError(f"image fetch HTTP {resp.status_code} for {img_url}")
            p = dest_dir / f"{post.platform}_{post.post_id}_{i:02d}.jpg"
            p.write_bytes(resp.content)
            paths.append(p)
    finally:
        if owned:
            cli.close()
    return paths


def _to_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
