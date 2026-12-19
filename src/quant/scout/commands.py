"""``quant.scout``'s CLI surface — harvest / triage / insights / video (qs-e1nu.11).

Registered into the root group by ``quant.cli``; adding a command here needs no edit
anywhere else.
"""

from __future__ import annotations

from pathlib import Path

import click


@click.command("insights")
@click.option("--date", "day", default=None, help="archive date YYYY-MM-DD (default: today UTC)")
@click.option("--arxiv-max", default=30, show_default=True)
@click.option("--github-limit", default=20, show_default=True)
@click.option(
    "--github-json",
    "github_json",
    type=click.Path(path_type=Path, exists=True, dir_okay=False),
    default=None,
    help="read GitHub repos from this JSON instead of calling api.github.com directly; in a cloud "
    "session, feed in the saved result of a site-wide MCP search_repositories search, bypassing "
    "the global search endpoint blocked by the proxy",
)
@click.option(
    "--root",
    type=click.Path(path_type=Path),
    default=None,
    help="insights root directory (default research/insights)",
)
def insights_cmd(
    day: str | None,
    arxiv_max: int,
    github_limit: int,
    github_json: Path | None,
    root: Path | None,
) -> None:
    """Generate the day's scout insights by methodology tier and archive them.

    Cron-friendly; idempotent by title.

    Pulls arXiv/GitHub live -> six-tier classification (data axis / capacity corner / structural
    window / who knows what / execution layer / formula-space archive tier) ->
    research/insights/items/<insight_id>.json; the web factor desk's "Scout insights" page reads
    the same directory. Curated insights are written to the same store with
    quant.scout.insights.post_insight.

    In a cloud session the egress proxy blocks the GitHub global search endpoint (the session is
    bound to authorized repos), and `scout()` degrades gracefully (the GitHub side is empty). To
    get GitHub insights in the cloud too: run a site-wide search with MCP search_repositories
    (GitHub App token, bypasses the proxy), save the returned JSON to disk, and feed it in with
    `--github-json <that file>` -- arXiv still goes live, and the digest does not care where the
    repos came from.
    """
    import json as _json
    from datetime import UTC, datetime

    from quant.scout import ScoutResult, arxiv_recent, github_repos_from_payload, scout
    from quant.scout.insights import CATEGORIES, daily_digest, save_insights

    date = day or datetime.now(tz=UTC).strftime("%Y-%m-%d")
    if github_json is not None:
        # arXiv goes live as usual; GitHub is bridged from a prefetched JSON (MCP/gh/real PAT).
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
        f"insights[{date}]: {len(insights)} items (tier1={tiers[1]} tier2={tiers[2]} "
        f"tier3 (formula archive)={tiers[3]}); six-tier methodology: "
        "quant.scout.insights.CATEGORIES"
        f" ({len(CATEGORIES)} tiers) -> {paths[0] if paths else '(no new items)'}"
    )


@click.command("scout-harvest")
@click.option("--date", "day", default=None, help="harvest date YYYY-MM-DD (default: today UTC)")
@click.option("--arxiv-max", default=30, show_default=True)
@click.option("--github-limit", default=20, show_default=True)
@click.option(
    "--github-json",
    "github_json",
    type=click.Path(path_type=Path, exists=True, dir_okay=False),
    default=None,
    help="read GitHub repos from this JSON instead (cloud sessions bypass the proxy-blocked "
    "global search, same as insights)",
)
@click.option(
    "--include-video",
    is_flag=True,
    help="also harvest new video-catalog items into the raw idea event log",
)
@click.option(
    "--video-limit",
    default=20,
    show_default=True,
    type=int,
    help="with --include-video, max items to pull per channel",
)
@click.option(
    "--root",
    type=click.Path(path_type=Path),
    default=None,
    help="idea funnel root directory (default research/ideas)",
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
    """Fetch scout sources -> normalize -> append to the raw idea event log.

    Idempotent: one immutable file per idea.

    Pipeline step one (ADR-0005): raw arXiv/GitHub ideas are content-hash deduplicated and written
    to research/ideas/raw/<idea_id>.json. Re-harvesting the same paper = same id = skipped. Next,
    use `quant triage-queue` to hand unreviewed ideas to a (scheduled) agent for review, and
    `quant triage-apply` to record the verdict.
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
    # Take the count baseline before anything is written to disk: video ideas are written to raw
    # per channel via record_fn before the catalog dedup advances (no lead is lost inside a crash
    # window), after which the unified record loop is an idempotent no-op for them, so
    # after-before stays accurate.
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
@click.option(
    "--json/--text",
    "as_json",
    default=True,
    help="--json prints JSON (default, for agents to consume); --text prints human-readable text",
)
@click.option(
    "--root", type=click.Path(path_type=Path), default=None, help="idea funnel root directory"
)
def triage_queue_cmd(as_json: bool, root: Path | None) -> None:
    """Derived projection: list raw ideas not yet reviewed (the set difference raw minus verdicts).

    A (scheduled) agent reads this queue, judges each item against the rubric, then calls
    `quant triage-apply` to record the verdict.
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
@click.option("--idea-id", "idea_id", required=True, help="idea_id in the raw event log")
@click.option(
    "--decision",
    type=click.Choice(["accept", "reject", "hold"]),
    required=True,
    help="review verdict: accept -> create a bd ticket; reject/hold -> archive only",
)
@click.option("--priority", type=int, default=None, help="required for accept: 0-4 (0 = highest)")
@click.option("--module", "module", default=None, help="required for accept: backlog module")
@click.option("--title", default="", help="ticket title for accept")
@click.option(
    "--rationale",
    default="",
    help="verdict rationale (kept for reject too: looked, said no, and why)",
)
@click.option("--reviewer", default="agent", show_default=True)
@click.option(
    "--root", type=click.Path(path_type=Path), default=None, help="idea funnel root directory"
)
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
    """Record a review verdict and project its output (ADR-0005).

    accept -> bd ticket (with the given priority); reject/hold -> archive.

    Idempotent: an idea is judged only once; a rerun returns the original ticket id and does
    not create a duplicate ticket.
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
        click.echo(f"{decision}[{idea_id}]: verdict archived (no ticket created)")


@click.command("triage-reconcile")
@click.option(
    "--root", type=click.Path(path_type=Path), default=None, help="idea funnel root directory"
)
@click.option("--json", "as_json", is_flag=True, help="Emit JSON mapping records")
def triage_reconcile_cmd(root: Path | None, as_json: bool) -> None:
    """Backfill accept verdicts from the legacy md fallback into real beads tickets.

    Does not rewrite the write-once verdict; the mapping record is written to
    research/ideas/reconcile/<idea_id>.json.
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
@click.option(
    "--root", type=click.Path(path_type=Path), default=None, help="idea funnel root directory"
)
@click.option(
    "--reviewer",
    default="rubric",
    show_default=True,
    help="written to verdict.reviewer; bd actor=scout-triage:<reviewer>",
)
@click.option(
    "--limit",
    type=int,
    default=None,
    help="max items to process this round (default: the whole queue)",
)
@click.option("--json", "as_json", is_flag=True, help="Emit JSON batch result")
def triage_run_cmd(
    root: Path | None,
    reviewer: str,
    limit: int | None,
    as_json: bool,
) -> None:
    """Scheduled entry: consume triage-queue -> rubric verdict -> apply (reject leaves a trace).

    Cron-friendly; `BEADS_ACTOR` can override the default ``scout-triage:<reviewer>``.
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
    help="download post images into this directory (image-text notes often carry key info "
    "only in the images; an agent reads them visually once saved)",
)
def scout_post_cmd(url: str, as_json: bool, images_dir: str | None) -> None:
    """Fetch one social post (Xiaohongshu note / X post) by URL, no login required.

    Xiaohongshu is scraped from the SSR page with a mobile UA (an xhslink.com short link or a full
    note URL; the xsec_token parameter must be kept); X goes through the public JSON of
    api.fxtwitter.com (for long-form articles only the link can be obtained). In a
    network-restricted sandbox the corresponding hosts must be allowlisted.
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
@click.option("--date", "day", default=None, help="archive date YYYY-MM-DD (default: today UTC)")
@click.option(
    "--channel",
    "channel_specs",
    multiple=True,
    help="only harvest these channels (repeatable); 'key=@handle' or a bare @handle/URL. "
    "Default = all known channels in the catalog",
)
@click.option(
    "--limit", default=None, type=int, help="max items to pull per channel (default: all)"
)
@click.option(
    "--insights-root",
    type=click.Path(path_type=Path),
    default=None,
    help="insights root directory (default research/insights)",
)
@click.option(
    "--catalog-root",
    type=click.Path(path_type=Path),
    default=None,
    help="video catalog root (default research/video_scout/data)",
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
    """Cron-friendly automatic entry for the video source.

    Refresh the channel catalog -> tier by metadata -> archive into the same insight store.

    Equivalent to `quant insights` for the arXiv/GitHub path, just with the source swapped to
    video (origin=auto:video, written to research/insights/items/<insight_id>.json, shown on the
    same web "Scout insights" page). Needs the [video] extra (`uv sync --extra video`). By
    default the channel list is derived from the catalog itself; distilling the full transcript
    and landing routes remain the agent's job (see research/video_scout/README.md).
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
                # no key= prefix: use the handle itself (without @) as the key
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
