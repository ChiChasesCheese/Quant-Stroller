"""Social-post scout tests (Xiaohongshu + X) — no network: MockTransport serves canned data."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from quant.scout.models import SocialPost
from quant.scout.social import (
    download_images,
    fetch_post,
    fetch_x_post,
    fetch_xhs_note,
    parse_fx_payload,
    parse_xhs_html,
)
from quant.scout.sources import ScoutNetworkError

_XHS_STATE = {
    "noteData": {
        "data": {
            "noteData": {
                "noteId": "6a3cec7f0000000006036a79",
                "type": "normal",
                "title": "Polymarket 能带来 Alpha 吗",
                "desc": "基于 28 次 FOMC 数据验证:事件 Alpha 是 3~10 天,不是分钟级。",
                "time": 1782381681000,
                "user": {"userId": "60adefe0", "nickName": "Toothless"},
                "tagList": [{"name": "polymarket"}, {"name": "FOMC"}],
                "interactInfo": {"likedCount": "72", "commentCount": "18", "shareCount": "33"},
                "imageList": [
                    {"width": 1440, "height": 2400, "urlDefault": "http://cdn.test/img0.jpg"},
                    {"width": 1440, "height": 2400, "urlDefault": "http://cdn.test/img1.jpg"},
                ],
            },
            "commentData": {
                "comments": [
                    {"user": {"nickname": "魔术师小拱"}, "content": "poly 会比债券市场更准吗?"},
                ]
            },
        }
    }
}
# XHS serialises its SSR state with literal `undefined` values — keep one in the
# fixture so the parser's normalisation stays covered.
_XHS_HTML = (
    "<html><body><script>window.__INITIAL_STATE__="
    + json.dumps(_XHS_STATE, ensure_ascii=False).replace(
        '"userId": "60adefe0"', '"userId": "60adefe0", "extra": undefined'
    )
    + "</script></body></html>"
)

_FX_PAYLOAD = {
    "code": 200,
    "tweet": {
        "id": "2058593013518237922",
        "url": "https://x.com/RuujSs/status/2058593013518237922",
        "text": "How to Build the Perfect Hedge: A Complete Framework",
        "created_at": "Sun May 24 16:56:35 +0000 2026",
        "author": {"name": "Ruuj", "screen_name": "RuujSs"},
        "likes": 193,
        "retweets": 40,
        "replies": 12,
        "media": {
            "photos": [
                {"url": "https://pbs.twimg.com/media/a.jpg"},
                {"url": "https://pbs.twimg.com/media/b.jpg"},
            ]
        },
    },
}


def test_parse_xhs_html_extracts_note() -> None:
    post = parse_xhs_html(_XHS_HTML, url="https://www.xiaohongshu.com/discovery/item/x")
    assert isinstance(post, SocialPost)
    assert post.platform == "xhs"
    assert post.post_id == "6a3cec7f0000000006036a79"
    assert post.title == "Polymarket 能带来 Alpha 吗"
    assert "FOMC" in post.text
    assert post.author == "Toothless"
    assert post.images == ("http://cdn.test/img0.jpg", "http://cdn.test/img1.jpg")
    assert post.tags == ("polymarket", "FOMC")
    assert post.comments == ("魔术师小拱: poly 会比债券市场更准吗?",)
    assert post.like_count == 72
    assert post.to_dict()["post_id"] == post.post_id


def test_parse_xhs_html_login_wall_raises() -> None:
    with pytest.raises(ScoutNetworkError, match="login"):
        parse_xhs_html("<html><body>登录后推荐更懂你的笔记</body></html>", url="u")


def test_fetch_xhs_note_follows_short_link_with_mobile_ua() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "xhslink.com":
            return httpx.Response(
                302, headers={"location": "https://www.xiaohongshu.com/discovery/item/abc"}
            )
        return httpx.Response(200, text=_XHS_HTML)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    post = fetch_xhs_note("http://xhslink.com/o/5tE3sweVVVd", client=client)
    assert post.post_id == "6a3cec7f0000000006036a79"
    assert all("Mobile" in r.headers["user-agent"] for r in seen)
    assert seen[-1].url.host == "www.xiaohongshu.com"


@pytest.mark.parametrize("host", ["xhslink.com", "xhslink.cn"])
def test_fetch_post_accepts_both_xhslink_tlds(host: str) -> None:
    """iOS share emits xhslink.cn, Android/older versions emit .com -- dispatch must accept both
    (else ValueError)."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == host:
            return httpx.Response(
                302, headers={"location": "https://www.xiaohongshu.com/discovery/item/abc"}
            )
        return httpx.Response(200, text=_XHS_HTML)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    post = fetch_post(f"https://{host}/o/7aQ3F8KZ1Dt", client=client)
    assert post.platform == "xhs"
    assert post.post_id == "6a3cec7f0000000006036a79"


def test_parse_fx_payload_maps_fields() -> None:
    post = parse_fx_payload(_FX_PAYLOAD)
    assert post.platform == "x"
    assert post.post_id == "2058593013518237922"
    assert post.author == "Ruuj (@RuujSs)"
    assert "Perfect Hedge" in post.text
    assert post.images == (
        "https://pbs.twimg.com/media/a.jpg",
        "https://pbs.twimg.com/media/b.jpg",
    )
    assert post.like_count == 193
    assert post.url.endswith("/2058593013518237922")


def test_fetch_x_post_accepts_full_url() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.fxtwitter.com"
        assert request.url.path == "/status/2058593013518237922"
        # fxtwitter 403s httpx's default UA — the fetcher must send a browser-like one
        assert "Mozilla" in request.headers["user-agent"]
        return httpx.Response(200, json=_FX_PAYLOAD)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    post = fetch_x_post("https://x.com/RuujSs/status/2058593013518237922", client=client)
    assert post.post_id == "2058593013518237922"


def test_fetch_post_dispatches_by_domain() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.fxtwitter.com":
            return httpx.Response(200, json=_FX_PAYLOAD)
        return httpx.Response(200, text=_XHS_HTML)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert fetch_post("https://www.xiaohongshu.com/explore/abc", client=client).platform == "xhs"
    assert fetch_post("https://x.com/RuujSs/status/205", client=client).platform == "x"
    assert fetch_post("https://twitter.com/a/status/205", client=client).platform == "x"
    with pytest.raises(ValueError, match="unsupported"):
        fetch_post("https://example.com/whatever", client=client)


def test_cli_scout_post_json(monkeypatch: pytest.MonkeyPatch) -> None:
    from click.testing import CliRunner

    from quant.cli import cli

    post = parse_xhs_html(_XHS_HTML, url="https://www.xiaohongshu.com/discovery/item/x")
    monkeypatch.setattr("quant.scout.fetch_post", lambda url: post)
    result = CliRunner().invoke(cli, ["scout-post", "http://xhslink.com/o/abc", "--json"])
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["post_id"] == "6a3cec7f0000000006036a79"
    assert payload["images"] == ["http://cdn.test/img0.jpg", "http://cdn.test/img1.jpg"]
    assert payload["saved_images"] == []


def test_download_images_writes_files_with_referer(tmp_path: Path) -> None:
    post = parse_xhs_html(_XHS_HTML, url="u")

    def handler(request: httpx.Request) -> httpx.Response:
        assert "xiaohongshu.com" in request.headers.get("referer", "")
        return httpx.Response(200, content=b"\xff\xd8fakejpg")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    paths = download_images(post, tmp_path, client=client)
    assert [p.name for p in paths] == [
        "xhs_6a3cec7f0000000006036a79_00.jpg",
        "xhs_6a3cec7f0000000006036a79_01.jpg",
    ]
    assert all(p.read_bytes().startswith(b"\xff\xd8") for p in paths)
