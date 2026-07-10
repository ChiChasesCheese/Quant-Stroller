"""Douyin scout tests — no network: httpx.MockTransport serves canned payloads."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from quant.scout.douyin import (
    DouyinClient,
    douyin_transcript,
    parse_aweme,
)
from quant.scout.models import DouyinVideo, VideoTranscript
from quant.scout.sources import ScoutNetworkError
from quant.scout.video import ScoutDependencyError

_AWEME = {
    "aweme_id": "7300000000000000001",
    "desc": "量化私募是怎么做风控的 #量化",
    "create_time": 1720000000,
    "author": {"nickname": "某量化博主", "sec_uid": "MS4wLjABAAAA_xyz"},
    "video": {"duration": 65000, "play_addr": {"url_list": ["https://v.douyin.com/a.mp4"]}},
    "statistics": {"digg_count": 1234, "play_count": 56789},
}


def _client(payload: dict, status: int = 200) -> DouyinClient:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=payload)

    http = httpx.Client(transport=httpx.MockTransport(handler), base_url="https://dy.local")
    return DouyinClient(base_url="https://dy.local", http=http)


def test_parse_aweme_maps_fields() -> None:
    v = parse_aweme(_AWEME)
    assert isinstance(v, DouyinVideo)
    assert v.aweme_id == "7300000000000000001"
    assert v.desc.startswith("量化私募")
    assert v.author == "某量化博主"
    assert v.sec_uid == "MS4wLjABAAAA_xyz"
    assert v.duration_s == 65  # ms -> s
    assert v.digg_count == 1234
    assert v.play_count == 56789
    assert v.audio_url == "https://v.douyin.com/a.mp4"
    assert v.url.endswith(v.aweme_id)
    assert v.to_dict()["aweme_id"] == v.aweme_id


def test_client_requires_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("QUANT_DOUYIN_API", raising=False)
    with pytest.raises(ScoutDependencyError, match="QUANT_DOUYIN_API"):
        DouyinClient()


def test_client_base_url_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUANT_DOUYIN_API", "https://dy.example")
    c = DouyinClient()
    assert c.base_url == "https://dy.example"


def test_fetch_one_video() -> None:
    c = _client({"code": 200, "data": {"aweme_detail": _AWEME}})
    v = c.video("7300000000000000001")
    assert v.aweme_id == "7300000000000000001"


def test_user_videos_parses_list_and_cursor() -> None:
    payload = {
        "code": 200,
        "data": {"aweme_list": [_AWEME], "max_cursor": 1720000001, "has_more": 1},
    }
    c = _client(payload)
    videos, cursor, has_more = c.user_videos("MS4wLjABAAAA_xyz")
    assert len(videos) == 1
    assert cursor == 1720000001
    assert has_more is True


def test_http_error_wrapped_as_network_error() -> None:
    c = _client({}, status=500)
    with pytest.raises(ScoutNetworkError, match=r"dy\.local"):
        c.video("123")


def test_douyin_transcript_via_injected_seams(tmp_path: Path) -> None:
    v = parse_aweme(_AWEME)

    def fake_fetch_audio(video: DouyinVideo, dest: Path) -> Path:
        p = dest / f"{video.aweme_id}.wav"
        p.write_bytes(b"fake-audio")
        return p

    def fake_transcribe(audio_path: Path) -> str:
        assert audio_path.exists()
        return "量化私募的风控其实是三道防线"

    tr = douyin_transcript(
        v, fetch_audio=fake_fetch_audio, transcribe=fake_transcribe, workdir=tmp_path
    )
    assert isinstance(tr, VideoTranscript)
    assert tr.video_id == v.aweme_id
    assert tr.language == "zh"
    assert "风控" in tr.text
