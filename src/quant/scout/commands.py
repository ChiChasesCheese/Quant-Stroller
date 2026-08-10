"""``quant.scout``'s CLI surface — harvest / triage / insights / video (qs-e1nu.11).

Registered into the root group by ``quant.cli``; adding a command here needs no edit
anywhere else.
"""

from __future__ import annotations

from pathlib import Path

import click


@click.command("insights")
@click.option("--date", "day", default=None, help="归档日期 YYYY-MM-DD(默认今天 UTC)")
@click.option("--arxiv-max", default=30, show_default=True)
@click.option("--github-limit", default=20, show_default=True)
@click.option(
    "--github-json",
    "github_json",
    type=click.Path(path_type=Path, exists=True, dir_okay=False),
    default=None,
    help="改从此 JSON 读 GitHub repos(而非直连 api.github.com);云会话用 MCP "
    "search_repositories 全站搜索的结果落盘后喂进来,绕过被代理挡死的全局搜索端点",
)
@click.option(
    "--root",
    type=click.Path(path_type=Path),
    default=None,
    help="洞见根目录(默认 research/insights)",
)
def insights_cmd(
    day: str | None,
    arxiv_max: int,
    github_limit: int,
    github_json: Path | None,
    root: Path | None,
) -> None:
    """按方法论分档生成当日 scout 洞见并归档(cron 友好,按标题幂等)。

    live 拉 arXiv/GitHub -> 六档分类(数据轴/容量角落/结构窗口/谁知道什么/执行层/
    公式空间存档档)-> research/insights/items/<insight_id>.json;web 因子台「Scout 洞见」页
    直接读同一目录。curated 洞见用 quant.scout.insights.post_insight 写同一存储。

    云会话里 egress 代理会挡死 GitHub 全局搜索端点(会话被绑定到授权仓库),`scout()`
    对此优雅降级(GitHub 那路空)。要在云里也拿到 GitHub 洞见:用 MCP 的
    search_repositories(GitHub App 令牌,不走代理)全站搜索,把返回 JSON 落盘,再
    `--github-json 该文件` 喂进来——arXiv 仍走 live,digest 不关心 repos 从哪来。
    """
    import json as _json
    from datetime import UTC, datetime

    from quant.scout import ScoutResult, arxiv_recent, github_repos_from_payload, scout
    from quant.scout.insights import CATEGORIES, daily_digest, save_insights

    date = day or datetime.now(tz=UTC).strftime("%Y-%m-%d")
    if github_json is not None:
        # arXiv 照常 live;GitHub 从预取的 JSON 桥接(MCP/gh/真实 PAT 均可)。
        repos = github_repos_from_payload(_json.loads(github_json.read_text()), limit=github_limit)
        result = ScoutResult(papers=arxiv_recent(max_results=arxiv_max), repos=repos)
    else:
        result = scout(arxiv_max=arxiv_max, github_limit=github_limit)
    insights = daily_digest(date, result)
    paths = save_insights(insights, root=root)
    tiers = {1: 0, 2: 0, 3: 0}
    for i in insights:
        tiers[i.tier] += 1
    click.echo(
        f"insights[{date}]: {len(insights)} 条(tier1={tiers[1]} tier2={tiers[2]} "
        f"tier3(公式存档)={tiers[3]}),六档方法论见 quant.scout.insights.CATEGORIES"
        f"({len(CATEGORIES)} 档)-> {paths[0] if paths else '(无新条目)'}"
    )


@click.command("scout-harvest")
@click.option("--date", "day", default=None, help="harvest 日期 YYYY-MM-DD(默认今天 UTC)")
@click.option("--arxiv-max", default=30, show_default=True)
@click.option("--github-limit", default=20, show_default=True)
@click.option(
    "--github-json",
    "github_json",
    type=click.Path(path_type=Path, exists=True, dir_okay=False),
    default=None,
    help="改从此 JSON 读 GitHub repos(云会话绕过被代理挡死的全局搜索,同 insights)",
)
@click.option("--include-video", is_flag=True, help="同时采视频目录新条目进 raw idea 事件日志")
@click.option(
    "--video-limit",
    default=20,
    show_default=True,
    type=int,
    help="--include-video 时每频道最多拉多少条",
)
@click.option(
    "--root",
    type=click.Path(path_type=Path),
    default=None,
    help="想法漏斗根目录(默认 research/ideas)",
)
def scout_harvest_cmd(
    day: str | None,
    arxiv_max: int,
    github_limit: int,
    github_json: Path | None,
    include_video: bool,
    video_limit: int,
    root: Path | None,
) -> None:
    """抓取 scout 源 → 规范化 → 追加进 raw idea 事件日志(幂等,一 idea 一不可变文件)。

    管线第一步(ADR-0005):把 arXiv/GitHub 原始想法 content-hash 去重后落
    research/ideas/raw/<idea_id>.json。同一篇论文重抓 = 同 id = 跳过。下一步用
    `quant triage-queue` 取未复审想法交给(定时)agent 复审、`quant triage-apply` 落判决。
    """
    import json as _json
    from datetime import UTC, datetime

    from quant.scout import ScoutResult, arxiv_recent, github_repos_from_payload, scout
    from quant.scout.triage import RawIdea, load_raw_ideas, record_raw_idea

    date = day or datetime.now(tz=UTC).strftime("%Y-%m-%d")
    if github_json is not None:
        repos = github_repos_from_payload(_json.loads(github_json.read_text()), limit=github_limit)
        result = ScoutResult(papers=arxiv_recent(max_results=arxiv_max), repos=repos)
    else:
        result = scout(arxiv_max=arxiv_max, github_limit=github_limit)
    ideas = [RawIdea.from_arxiv(p, harvested_at=date) for p in result.papers]
    ideas += [RawIdea.from_repo(r, harvested_at=date) for r in result.repos]
    # 计数基线在任何落盘之前取:视频想法经 record_fn 逐频道先落 raw 再推进 catalog 去重
    # (崩溃窗口内不丢线索),之后统一 record 循环对它们是幂等 no-op,after-before 仍准确。
    before = len(load_raw_ideas(root=root))
    if include_video:
        from quant.scout.video_pipeline import harvest_video_ideas

        ideas += harvest_video_ideas(
            date=date,
            limit=video_limit,
            record_fn=lambda idea: record_raw_idea(idea, root=root),
        )
    for idea in ideas:
        record_raw_idea(idea, root=root)
    after = len(load_raw_ideas(root=root))
    click.echo(
        f"harvest[{date}]: 抓到 {len(ideas)} 条,新增 {after - before} 条到 raw 事件日志"
        f"(其余为已见去重)-> 待复审队列 {len(load_raw_ideas(root=root))} 总量"
    )


@click.command("triage-queue")
@click.option("--json", "as_json", is_flag=True, default=True, help="Emit JSON(默认,给 agent 消费)")
@click.option("--root", type=click.Path(path_type=Path), default=None, help="想法漏斗根目录")
def triage_queue_cmd(as_json: bool, root: Path | None) -> None:
    """派生投影:列出还没被复审的 raw 想法(raw 减 verdicts 的集合差)。

    (定时)agent 读这个队列,逐条按 rubric 判决,再调 `quant triage-apply` 落判决。
    """
    import json as _json

    from quant.scout.triage import triage_queue

    queue = triage_queue(root=root)
    if as_json:
        click.echo(_json.dumps(queue, indent=2, ensure_ascii=False))
        return
    for idea in queue:
        click.echo(f"[{idea['source']}] {idea['idea_id']}  {idea['title'][:80]}")


@click.command("triage-apply")
@click.option("--idea-id", "idea_id", required=True, help="raw 事件日志里的 idea_id")
@click.option(
    "--decision",
    type=click.Choice(["accept", "reject", "hold"]),
    required=True,
    help="复审判决:accept→建 bd 票;reject/hold→只留判决归档",
)
@click.option("--priority", type=int, default=None, help="accept 必填:0-4(0 最高)")
@click.option("--module", "module", default=None, help="accept 必填:backlog 模块")
@click.option("--title", default="", help="accept 的 ticket 标题")
@click.option("--rationale", default="", help="判决理由(reject 也留痕:看过、说不、为什么)")
@click.option("--reviewer", default="agent", show_default=True)
@click.option("--root", type=click.Path(path_type=Path), default=None, help="想法漏斗根目录")
def triage_apply_cmd(
    idea_id: str,
    decision: str,
    priority: int | None,
    module: str | None,
    title: str,
    rationale: str,
    reviewer: str,
    root: Path | None,
) -> None:
    """记录一条复审判决并投影出口(ADR-0005):accept→bd 票(用给定 priority);reject/hold→归档。

    幂等:同一 idea 只判一次,重跑返回原 ticket id、不重复建票。
    """
    from datetime import UTC, datetime

    from quant.scout.triage import Verdict, apply_verdict

    verdict = Verdict(
        idea_id=idea_id,
        decision=decision,
        rationale=rationale,
        priority=priority,
        module=module,
        title=title,
        reviewer=reviewer,
        reviewed_at=datetime.now(tz=UTC).strftime("%Y-%m-%d"),
    )
    ticket = apply_verdict(verdict, root=root)
    if decision == "accept":
        click.echo(f"accept[{idea_id}]: p{priority} {module} -> ticket {ticket or '(md fallback)'}")
    else:
        click.echo(f"{decision}[{idea_id}]: 已留判决归档(未建票)")


@click.command("triage-reconcile")
@click.option("--root", type=click.Path(path_type=Path), default=None, help="想法漏斗根目录")
@click.option("--json", "as_json", is_flag=True, help="Emit JSON mapping records")
def triage_reconcile_cmd(root: Path | None, as_json: bool) -> None:
    """把 legacy md fallback 的 accept verdict 回灌成真实 beads tickets。

    不改写 write-once verdict;映射记录写到 research/ideas/reconcile/<idea_id>.json。
    """
    import json as _json

    from quant.scout.triage import reconcile_md_fallbacks

    mappings = reconcile_md_fallbacks(root=root)
    if as_json:
        click.echo(_json.dumps(mappings, ensure_ascii=False, indent=2))
        return
    click.echo(f"triage-reconcile: mapped {len(mappings)} md fallback accept(s) to beads")
    for row in mappings:
        click.echo(f"{row['idea_id']}: {row['md_ticket_id']} -> {row['bd_ticket_id']}")


@click.command("triage-run")
@click.option("--root", type=click.Path(path_type=Path), default=None, help="想法漏斗根目录")
@click.option(
    "--reviewer",
    default="rubric",
    show_default=True,
    help="写入 verdict.reviewer;bd actor=scout-triage:<reviewer>",
)
@click.option("--limit", type=int, default=None, help="本轮最多处理条数(默认全队列)")
@click.option("--json", "as_json", is_flag=True, help="Emit JSON batch result")
def triage_run_cmd(
    root: Path | None,
    reviewer: str,
    limit: int | None,
    as_json: bool,
) -> None:
    """定时入口:消费 triage-queue → rubric 判决 → apply(reject 留痕)。

    cron 友好;`BEADS_ACTOR` 可覆盖默认 ``scout-triage:<reviewer>``。Prefect 等价入口:
    ``uv run python -m quant.scheduler.flows.triage``(flow name ``scout-triage``)。
    """
    import json as _json

    from quant.scout.agent import run_triage_agent

    batch = run_triage_agent(root=root, reviewer=reviewer, limit=limit)
    if as_json:
        click.echo(_json.dumps(batch.to_dict(), ensure_ascii=False, indent=2))
        return
    click.echo(
        f"triage-run[{reviewer}]: queued={batch.n_queued} "
        f"accept={batch.n_accept} reject={batch.n_reject} hold={batch.n_hold}"
    )


@click.command("scout")
@click.option("--source", type=click.Choice(["all", "arxiv", "github"]), default="all")
@click.option("--arxiv-max", default=30, show_default=True, help="Max arXiv preprints")
@click.option("--github-limit", default=20, show_default=True, help="Max GitHub repos")
@click.option("--github-query", default=None, help="Override GitHub search query")
@click.option("--json", "as_json", is_flag=True, help="Emit JSON (for agent consumption)")
def scout_cmd(
    source: str,
    arxiv_max: int,
    github_limit: int,
    github_query: str | None,
    as_json: bool,
) -> None:
    """Fetch real-time strategy ideas (arXiv q-fin + GitHub activity).

    Hits export.arxiv.org / api.github.com live — allowlist those hosts if the
    environment is network-restricted. Use --json to parse programmatically.
    """
    import json as _json

    from quant.scout import DEFAULT_GITHUB_QUERY, arxiv_recent, github_search, scout

    gq = github_query or DEFAULT_GITHUB_QUERY
    if source == "arxiv":
        payload: dict[str, list[dict[str, object]]] = {
            "papers": [p.to_dict() for p in arxiv_recent(max_results=arxiv_max)]
        }
    elif source == "github":
        payload = {"repos": [r.to_dict() for r in github_search(gq, limit=github_limit)]}
    else:
        payload = scout(arxiv_max=arxiv_max, github_query=gq, github_limit=github_limit).to_dict()

    if as_json:
        click.echo(_json.dumps(payload, indent=2, ensure_ascii=False))
        return
    for p in payload.get("papers", []):
        click.echo(f"[arxiv] {str(p['published'])[:10]} {p['arxiv_id']}  {p['title']}")
    for r in payload.get("repos", []):
        click.echo(
            f"[gh] ★{r['stars']:>6} {str(r['pushed_at'])[:10]} "
            f"{r['full_name']}  {str(r['description'])[:80]}"
        )


@click.command("scout-post")
@click.argument("url")
@click.option("--json", "as_json", is_flag=True, help="Emit JSON (for agent consumption)")
@click.option(
    "--images-dir",
    default=None,
    help="下载帖子图片到该目录(图文笔记关键信息常只在图里,落盘后由 agent 视觉读图)",
)
def scout_post_cmd(url: str, as_json: bool, images_dir: str | None) -> None:
    """Fetch one social post (小红书笔记 / X 推文) by URL, no login required.

    小红书走移动端 UA 的 SSR 抓取(xhslink.com 短链或完整笔记 URL,需保留
    xsec_token 参数);X 走 api.fxtwitter.com 公开 JSON(长文 article 只能拿到
    链接)。网络受限沙箱需 allowlist 对应主机。
    """
    import json as _json
    from pathlib import Path

    from quant.scout import download_images, fetch_post

    post = fetch_post(url)
    saved: list[str] = []
    if images_dir and post.images:
        saved = [str(p) for p in download_images(post, Path(images_dir))]
    if as_json:
        payload = post.to_dict() | {"saved_images": saved}
        click.echo(_json.dumps(payload, indent=2, ensure_ascii=False))
        return
    click.echo(f"[{post.platform}] {post.title or post.url}")
    click.echo(f"author: {post.author}  likes: {post.like_count}  comments: {post.comment_count}")
    click.echo(post.text)
    if post.tags:
        click.echo("tags: " + ", ".join(post.tags))
    if post.images:
        click.echo(
            f"images: {len(post.images)}"
            + (f" -> {images_dir}" if saved else " (use --images-dir to download)")
        )
    for c in post.comments:
        click.echo(f"  💬 {c}")


@click.command("scout-video")
@click.option("--channel", default=None, help="Channel handle (@QuantPy) or URL — list its videos")
@click.option("--query", default=None, help="YouTube search query (ytsearch)")
@click.option("--transcript", "video_id", default=None, help="Fetch one video's transcript text")
@click.option("--limit", default=30, show_default=True, help="Max videos to list")
@click.option(
    "--sync",
    "sync_key",
    default=None,
    help="Upsert --channel listing into the catalog under this channel key",
)
@click.option(
    "--harvest",
    "harvest_key",
    default=None,
    help="Batch-fetch pending transcripts for this channel key ('all' = every channel)",
)
@click.option(
    "--harvest-limit", default=25, show_default=True, help="Max transcripts per harvest batch"
)
@click.option(
    "--sleep", "sleep_s", default=4.0, show_default=True, help="Seconds between transcript fetches"
)
@click.option("--status", is_flag=True, help="Show catalog harvest progress per channel")
@click.option("--json", "as_json", is_flag=True, help="Emit JSON (for agent consumption)")
def scout_video_cmd(
    channel: str | None,
    query: str | None,
    video_id: str | None,
    limit: int,
    sync_key: str | None,
    harvest_key: str | None,
    harvest_limit: int,
    sleep_s: float,
    status: bool,
    as_json: bool,
) -> None:
    """Video-content scout: listings / search / transcripts / catalog harvest.

    Needs the [video] extra (`uv sync --extra video`). Metadata-only via yt-dlp
    (never downloads media); transcripts via a two-channel chain (API → yt-dlp
    json3) that survives cloud-IP throttling. The catalog
    (research/video_scout/data/catalog.csv + transcripts/) is the point-query
    table over everything harvested; --harvest checkpoints per video and
    resumes from where a block stopped it.
    """
    import json as _json

    from quant.scout import channel_videos, search_videos, video_transcript
    from quant.scout.video_store import VideoCatalog, harvest_transcripts

    if status:
        cat = VideoCatalog()
        click.echo(cat.summary().to_string(index=False))
        return
    if harvest_key is not None:
        cat = VideoCatalog()
        key = None if harvest_key == "all" else harvest_key
        stats = harvest_transcripts(cat, channel_key=key, limit=harvest_limit, sleep_s=sleep_s)
        click.echo(_json.dumps(stats))
        return
    if video_id is not None:
        tr = video_transcript(video_id)
        if as_json:
            click.echo(_json.dumps(tr.to_dict(), ensure_ascii=False))
        else:
            click.echo(f"[{tr.language}{' auto' if tr.is_generated else ''}] {tr.text}")
        return
    if channel is not None:
        videos = channel_videos(channel, limit=limit if sync_key is None else None)
        if sync_key is not None:
            cat = VideoCatalog()
            added = len(cat.upsert_videos(sync_key, videos))
            click.echo(f"synced {sync_key}: {len(videos)} listed, {added} new in catalog")
            return
    elif query is not None:
        videos = search_videos(query, limit=limit)
    else:
        raise click.UsageError(
            "pass one of --channel / --query / --transcript / --harvest / --status"
        )
    if as_json:
        click.echo(_json.dumps([v.to_dict() for v in videos], indent=1, ensure_ascii=False))
        return
    for v in videos:
        views = f"{v.view_count:,}" if v.view_count is not None else "?"
        dur = f"{v.duration_s // 60}m" if v.duration_s is not None else "?"
        click.echo(f"[{v.video_id}] {dur:>5} {views:>12} views  {v.title}")


@click.command("video-insights")
@click.option("--date", "day", default=None, help="归档日期 YYYY-MM-DD(默认今天 UTC)")
@click.option(
    "--channel",
    "channel_specs",
    multiple=True,
    help="只采这些频道(可重复);'key=@handle' 或裸 @handle/URL。缺省=目录里所有已知频道",
)
@click.option("--limit", default=None, type=int, help="每频道最多拉多少条(默认全量)")
@click.option(
    "--insights-root",
    type=click.Path(path_type=Path),
    default=None,
    help="洞见根目录(默认 research/insights)",
)
@click.option(
    "--catalog-root",
    type=click.Path(path_type=Path),
    default=None,
    help="视频目录根(默认 research/video_scout/data)",
)
@click.option("--json", "as_json", is_flag=True, help="Emit JSON (for agent consumption)")
def video_insights_cmd(
    day: str | None,
    channel_specs: tuple[str, ...],
    limit: int | None,
    insights_root: Path | None,
    catalog_root: Path | None,
    as_json: bool,
) -> None:
    """视频源的 cron 友好自动入口:刷新频道目录 → 元数据分档 → 归档同一洞见存储。

    等价于 arXiv/GitHub 那条的 `quant insights`,只是源换成视频(origin=auto:video,
    落 research/insights/items/<insight_id>.json,web「Scout 洞见」页同页展示)。需要 [video]
    extra(`uv sync --extra video`)。缺省从目录自身派生频道清单;读转录全文的蒸馏
    与落地路由仍是 agent 的活(见 research/video_scout/README.md)。
    """
    import json as _json
    from datetime import UTC, datetime

    from quant.scout.video_pipeline import run_video_insights
    from quant.scout.video_store import VideoCatalog

    date = day or datetime.now(tz=UTC).strftime("%Y-%m-%d")
    catalog = VideoCatalog(catalog_root) if catalog_root is not None else VideoCatalog()

    channels: dict[str, str] | None = None
    if channel_specs:
        channels = {}
        for spec in channel_specs:
            key, sep, ref = spec.partition("=")
            if sep:
                channels[key.strip()] = ref.strip()
            else:
                # 无 key= 前缀:用 handle 本身(去 @)当 key
                channels[key.strip().lstrip("@")] = key.strip()

    report = run_video_insights(
        date=date,
        channels=channels,
        catalog=catalog,
        insights_root=insights_root,
        limit=limit,
    )
    if as_json:
        click.echo(
            _json.dumps(
                {
                    "date": report.date,
                    "channels_synced": report.channels_synced,
                    "new_videos": report.new_videos,
                    "blocked": report.blocked,
                    "tier_counts": report.tier_counts,
                    "insight_paths": [str(p) for p in report.insight_paths],
                },
                ensure_ascii=False,
            )
        )
        return
    click.echo(report.summary_line())


def register(cli: click.Group) -> None:
    """Add this package's commands to the root group (see ``quant.cli``)."""
    cli.add_command(insights_cmd)
    cli.add_command(scout_harvest_cmd)
    cli.add_command(triage_queue_cmd)
    cli.add_command(triage_apply_cmd)
    cli.add_command(triage_reconcile_cmd)
    cli.add_command(triage_run_cmd)
    cli.add_command(scout_cmd)
    cli.add_command(scout_post_cmd)
    cli.add_command(scout_video_cmd)
    cli.add_command(video_insights_cmd)
