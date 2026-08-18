"""scout 社交源(小红书 / X)已退休(qs-6yyk.7,收缩 epic qs-6yyk)。

证据(审计 S2,事件日志聚合):``research/ideas/raw`` 146 条 raw idea → arxiv 124 / github 19 /
video 3 / **social 0**。``quant.scout.social``(232 LOC)+ CLI ``scout-post`` + ``SocialPost``
模型 + ``RawIdea.from_social`` 在 src/ 里没有任何 CLI 之外的消费者;ADR-0005 把 scout 定义为
「事件日志 + agent 复审」,不是多源框架 —— 零转化源退休。

**抖音适配器刻意保留**(用户裁决):``quant.scout.douyin`` 是视频管线的入口能力(未来研究抖音
视频算法思路),不是零产出的「源」;它的去留归 qs-6yyk.26 视频线裁决。本探针把它钉成阳性对照。

这是 task 票的收尾探针,不是 bug 探针:同一 PR 内先红后绿,所以**不带** xfail 标记 ——
它的角色是永久回归守卫(有人再把 social/douyin 加回来会立刻红)。

阳性对照钉住的是「探针测的是 social 这一个模块,不是 scout 包整体」:arxiv/github 源与
douyin 适配器仍可 import,``quant --help`` 仍列出 ``scout`` / ``insights``。视频线(video.py 等)
刻意不在本探针范围 —— 它的去留归 qs-6yyk.26 裁决。
"""

from __future__ import annotations

from importlib.util import find_spec

from click.testing import CliRunner

from quant.cli import cli


def _root_help() -> str:
    result = CliRunner().invoke(cli, ["--help"])
    assert result.exit_code == 0, result.output
    return result.output


def test_retired_social_module_is_gone() -> None:
    assert find_spec("quant.scout.social") is None, (
        "quant.scout.social 应已退休(146 条 raw idea 中 0 条来自它)"
    )


def test_retired_social_model_is_gone_from_scout_models() -> None:
    import quant.scout.models as models

    assert not hasattr(models, "SocialPost")


def test_scout_package_no_longer_exports_social() -> None:
    import quant.scout as scout

    retired = {"SocialPost", "download_images", "fetch_post", "fetch_x_post", "fetch_xhs_note"}
    assert retired.isdisjoint(scout.__all__)
    assert not any(hasattr(scout, name) for name in retired)


def test_scout_post_command_is_gone_from_cli_help() -> None:
    assert "scout-post" not in _root_help()


def test_surviving_scout_sources_still_importable_positive_control() -> None:
    """阳性对照:同一判据施加在存活模块上必须为「在」——证明探针测的是模块,不是拼写。"""
    assert find_spec("quant.scout.sources") is not None  # arxiv + github 源住在这里
    assert find_spec("quant.scout.triage") is not None

    from quant.scout import ArxivPaper, GitHubRepo, arxiv_recent, github_search
    from quant.scout.triage import RawIdea

    assert callable(arxiv_recent) and callable(github_search)
    assert ArxivPaper is not None and GitHubRepo is not None
    assert hasattr(RawIdea, "from_arxiv") and hasattr(RawIdea, "from_repo")


def test_douyin_adapter_is_kept_positive_control() -> None:
    """用户裁决:抖音适配器是视频管线入口能力,保留(去留归 qs-6yyk.26)。

    与 social 同一次收缩审计里出现、却走向相反 —— 正好证明探针测的是「哪个模块」,
    不是「scout 包里所有非 arxiv/github 的东西」。
    """
    assert find_spec("quant.scout.douyin") is not None

    from quant.scout import DouyinClient, DouyinVideo, douyin_transcript
    from quant.scout.models import DouyinVideo as ModelDouyinVideo

    assert DouyinVideo is ModelDouyinVideo
    assert callable(douyin_transcript) and DouyinClient is not None


def test_surviving_scout_commands_still_in_cli_help_positive_control() -> None:
    out = _root_help()
    for cmd in ("scout", "insights", "scout-harvest"):
        assert f"  {cmd} " in out, f"{cmd} 应仍在 quant --help 里"


def test_event_log_reader_tolerates_historical_unknown_source(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """事件日志读取器不因 source 退休而拒收历史事件:``source`` 是自由字符串,不是枚举。

    虽然归档里 social/douyin 各 0 条,但幂等 harvest 的契约是「旧文件永远可读」——
    构造一条 source=\"xhs\" 的 raw 事件写入 tmp 根,聚合器必须原样读回并计入。
    """
    from quant.scout.triage import RawIdea, load_raw_ideas, record_raw_idea

    idea = RawIdea(
        idea_id="deadbeef0001",
        source="xhs",
        title="历史遗留社交想法",
        url="http://xhslink.com/o/legacy",
        summary="一条退休前记录的 raw idea",
        bucket="other",
        harvested_at="2026-07-14",
        raw={"platform": "xhs"},
    )
    record_raw_idea(idea, root=tmp_path)
    back = load_raw_ideas(root=tmp_path)
    assert [rec["source"] for rec in back] == ["xhs"]
