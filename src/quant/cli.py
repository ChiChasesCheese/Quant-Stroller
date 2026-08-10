"""quant — unified CLI entry point.

Examples:
  quant ingest --symbol us.stock.AAPL --start 2023-01-01
  quant ingest --symbol crypto.spot.BTC/USDT --start 2023-01-01
  quant symbols
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

import click
from loguru import logger

from quant.core.symbols import Symbol
from quant.data.ingest import is_intraday, load_bars
from quant.data.macro.ingest import load_macro

if TYPE_CHECKING:
    import pandas as pd

    from quant.experiment.research_loop import PhaseResult, ResearchLoop

# The "1" in the 12-1 momentum: skip the most recent month so the formation
# return excludes the short-term reversal window.
_MOM_SKIP = 21


def _load_us_stock_panels(
    root: Path | str | None = None, timeframe: str = "1d"
) -> dict[str, pd.DataFrame]:
    """Committed-baseline panels for the offline commands (shared with the dashboard).

    Thin wrapper over :func:`quant.data.baseline.load_us_stock_panels` that keeps the
    missing-data failure a ClickException. (Kept as a module-level name so tests can patch
    ``quant.cli._load_us_stock_panels``.)
    """
    from quant.data.baseline import load_us_stock_panels

    try:
        return load_us_stock_panels(root=root, timeframe=timeframe)
    except FileNotFoundError as exc:
        raise click.ClickException(str(exc)) from exc


def _parse_date(s: str) -> datetime:
    if "T" in s or " " in s:
        dt = datetime.fromisoformat(s)
    else:
        dt = datetime.fromisoformat(s + "T00:00:00")
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt


@click.group()
@click.option("--log-level", default="INFO", show_default=True)
def cli(log_level: str) -> None:
    logger.remove()
    logger.add(sys.stderr, level=log_level.upper())


@cli.command()
@click.option("--symbol", "-s", required=True, help="e.g. us.stock.AAPL or crypto.spot.BTC/USDT")
@click.option("--start", required=True, help="YYYY-MM-DD")
@click.option("--end", default=None, help="YYYY-MM-DD (default: now)")
@click.option("--timeframe", "-t", default="1d", show_default=True)
@click.option("--parquet/--no-parquet", default=False, help="Also write parquet archive")
@click.option(
    "--exchange", default=None, help="Crypto exchange override (e.g. kraken, okx, coinbase)"
)
def ingest(
    symbol: str, start: str, end: str | None, timeframe: str, parquet: bool, exchange: str | None
) -> None:
    """Fetch and persist historical bars."""
    sym = Symbol.parse(symbol)
    start_dt = _parse_date(start)
    end_dt = _parse_date(end) if end else None

    if is_intraday(timeframe):
        # Intraday routes to EODHD's intraday endpoint + the local (gitignored)
        # parquet IntradayStore, cache-first; the daily EOD path doesn't apply.
        from quant.data.sources.eodhd_intraday_src import EODHDIntradaySource
        from quant.data.storage.intraday_store import IntradayStore

        df = load_bars(
            sym,
            start=start_dt,
            end=end_dt,
            timeframe=timeframe,
            source=EODHDIntradaySource(),
            store=IntradayStore(),
        )
        click.echo(f"Wrote {len(df)} intraday rows for {sym} @ {timeframe} (data/intraday/)")
        return

    from quant.data.ingest import ingest as do_ingest
    from quant.data.storage.parquet_store import ParquetStore

    pq = ParquetStore() if parquet else None
    df = do_ingest(
        sym, start=start_dt, end=end_dt, timeframe=timeframe, parquet=pq, crypto_exchange=exchange
    )
    click.echo(f"Wrote {len(df)} rows for {sym} @ {timeframe}")


@cli.command()
def symbols() -> None:
    """List symbols known to DuckDB."""
    from quant.data.storage.duckdb_store import DuckDBStore

    with DuckDBStore() as store:
        rows = store.symbols()
    for r in rows:
        click.echo(r)


@cli.command()
@click.option("--symbol", "-s", required=True)
@click.option("--timeframe", "-t", default="1d", show_default=True)
@click.option("--strategy", default="sma_crossover", show_default=True)
@click.option("--fast", default=20, show_default=True)
@click.option("--slow", default=50, show_default=True)
@click.option("--cash", default=100_000.0, show_default=True)
@click.option(
    "--commission-bps",
    default=None,
    type=float,
    help="Override per-fill commission (bps of notional); default uses the venue-native fee.",
)
def backtest(
    symbol: str,
    timeframe: str,
    strategy: str,
    fast: int,
    slow: int,
    cash: float,
    commission_bps: float | None,
) -> None:
    """Run an execution-realistic backtest on stored bars (NautilusEngine)."""
    from quant.backtest.nautilus_engine import NautilusEngine
    from quant.data.storage.duckdb_store import DuckDBStore
    from quant.strategy.sma_crossover import SmaCrossover

    sym = Symbol.parse(symbol)
    with DuckDBStore() as store:
        bars = store.read_bars(sym, timeframe)
    if bars.empty:
        click.echo(f"No bars for {sym}; run `quant ingest` first.")
        sys.exit(2)

    if strategy == "sma_crossover":
        strat = SmaCrossover(fast=fast, slow=slow)
    else:
        click.echo(f"Unknown strategy: {strategy}")
        sys.exit(2)

    ppy = 365 if sym.market == "crypto" else 252
    try:
        result = NautilusEngine(starting_balance=cash, commission_bps=commission_bps).run(
            bars, strat, symbol=symbol, periods_per_year=ppy
        )
    except ModuleNotFoundError:
        click.echo("NautilusEngine needs the [nautilus] extra: uv sync --extra nautilus")
        sys.exit(2)
    click.echo(f"\nBacktest: {sym} / {strat.name} / engine=nautilus")
    click.echo("-" * 50)
    for k, v in result.summary().items():
        click.echo(f"  {k:16s} {v: .4f}")


@cli.command("show")
@click.option("--symbol", "-s", required=True)
@click.option("--timeframe", "-t", default="1d", show_default=True)
@click.option("--limit", "-n", default=10, show_default=True)
def show(symbol: str, timeframe: str, limit: int) -> None:
    """Show the last N bars for a symbol from DuckDB."""
    from quant.data.storage.duckdb_store import DuckDBStore

    sym = Symbol.parse(symbol)
    with DuckDBStore() as store:
        df = store.read_bars(sym, timeframe)
    if df.empty:
        click.echo(f"No data for {sym} @ {timeframe}")
        return
    click.echo(df.tail(limit).to_string(index=False))


@cli.command("check-ledger-charges")
@click.option(
    "--root",
    "roots",
    multiple=True,
    help="Scratch/pod ledger dir to scan (repeatable). Default: every */ledger under research/.",
)
@click.option(
    "--pods",
    "pods_dir",
    default="research/pods",
    show_default=True,
    help="Pod directory to audit for verdicts the ledger cannot account for.",
)
def check_ledger_charges_cmd(roots: tuple[str, ...], pods_dir: str) -> None:
    """FAIL if a scratch/pod ledger holds searches the canonical history has never seen.

    ``promote_scratch`` is deliberately explicit — a sandbox sweep's rows never become shared
    history by accident. The hole is that FORGETTING it is silent: pod H's 45 searches lived only
    in a pod-local ledger, so the next run on that family read ``prior=0`` and got a
    normal-looking PASS standing on a bar that was too low. Over-charging is loud; under-charging
    is not. This turns the omission into a red build (qs-rl86).

    Scope caveat, stated because it decides where this is worth running: it can only see ledgers
    on the machine it runs on. Pods execute on fornax, so that is where it earns its keep — in
    cloud CI it sees only what is committed.
    """
    from quant.experiment.ledger import (
        LEGACY_UNCHARGED_PODS,
        load_ledger,
        pod_verdicts_without_ledger,
        readable_ledger,
        unpromoted_charges,
    )

    scan = [Path(r) for r in roots] or [p for p in Path("research").rglob("ledger") if p.is_dir()]
    found = unpromoted_charges(scan)

    # The second, more complete failure: a pod reached a verdict and NO ledger was ever written.
    # Only this half works in cloud CI — pod ledgers are gitignored and live on fornax, whereas
    # pod result JSONs are committed (qs-pfpf).
    pods = Path(pods_dir)
    gaps = (
        pod_verdicts_without_ledger(
            pods, load_ledger(readable_ledger()), allow=LEGACY_UNCHARGED_PODS
        )
        if pods.is_dir()
        else []
    )
    for g in gaps:
        click.echo(f"FAIL {g}")

    if not found and not gaps:
        click.echo(
            f"ok — {len(scan)} ledger root(s) scanned, every charge is in canonical; "
            f"{len(LEGACY_UNCHARGED_PODS)} pod(s) on the legacy allowlist"
        )
        return
    if not found:
        raise click.ClickException(f"{len(gaps)} pod verdict(s) the ledger cannot account for")
    by_family: dict[str, int] = {}
    for c in found:
        by_family[c.family] = by_family.get(c.family, 0) + c.n_trials
    for fam, trials in sorted(by_family.items(), key=lambda kv: -kv[1]):
        click.echo(f"FAIL {fam}: {trials} trials unpromoted")
    for c in found:
        click.echo(f"  {c}")
    raise click.ClickException(
        f"{len(found)} row(s) never reached the canonical history — future runs on these "
        f"families will be charged too little. Promote them: "
        f"python -c 'from quant.experiment.ledger import promote_scratch; promote_scratch(\"<dir>\")'"
    )


@cli.command("scoreboard")
@click.option("--ledger", default="research/ledger", show_default=True, help="Ledger root dir")
def scoreboard_cmd(ledger: str) -> None:
    """Print the honest research scoreboard: best Sharpe per family, what gate blocked it,
    and how few of all the families tried cleared every gate (the multiple-testing reality)."""
    from quant.experiment.ledger import load_ledger, scoreboard

    # Display seam: printing most of the history beats printing none, and nobody is charged
    # for what a terminal renders. Dropped files are named on stderr (LedgerReadDegraded).
    df = load_ledger(Path(ledger), tolerate_unreadable=True)
    if df.empty:
        click.echo(f"No experiments in {ledger}")
        return
    sb = scoreboard(df)
    # 按策略栈层分段:三层的 PASS 语义不同(alpha=DSR vs 0 / overlay=vs 裸 benchmark /
    # book=组合质量),永不同榜——overlay 的 beta+风控 Sharpe 不再冒充最强 alpha。
    titles = {
        "alpha": "alpha(选股/择时信号)",
        "overlay": "overlay(风险/仓位覆盖 — PASS≠alpha,该比裸 benchmark)",
        "book": "book(组合层)",
    }
    for stack, grp in sb.groupby("stack", sort=False):
        click.echo(f"\n== {titles.get(str(stack), str(stack))} ==")
        click.echo(
            grp.drop(columns="stack").to_string(index=False, float_format=lambda x: f"{x:+.2f}")
        )
    n_pass = int((sb["verdict"] == "PASS").sum())
    click.echo(
        f"\n{int(sb['n_runs'].sum())} runs / {len(sb)} families -> "
        f"{n_pass} cleared all four gates ({n_pass / len(sb):.0%})."
    )


@cli.command("insights")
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


@cli.command("scout-harvest")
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


@cli.command("triage-queue")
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


@cli.command("triage-apply")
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


@cli.command("triage-reconcile")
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


@cli.command("triage-run")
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


@cli.command("scout")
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


@cli.command("scout-post")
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


@cli.command("scout-video")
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


@cli.command("video-insights")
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


@cli.command("jungle-autoloop")
@click.option("--market", default="us.stock", show_default=True)
@click.option("--batch-size", default=3, show_default=True, type=int)
@click.option("--seed", default=0, show_default=True, type=int)
@click.option(
    "--dry-run",
    is_flag=True,
    help="Plan propose+mutate waves without calling run_queue / writing ledger",
)
@click.option(
    "--ledger-root",
    type=click.Path(path_type=Path),
    default=None,
    help="Ledger root (default research/ledger/jungle_autoloop)",
)
@click.option(
    "--n-jobs",
    default=1,
    show_default=True,
    type=int,
    help=(
        "loky processes for run_queue (1 = serial). Safe even though the autoloop stamps ONE "
        "family on the whole campaign: run_queue runs the ledger charge/write serially, in "
        "queue order, in the main process regardless of --n-jobs (qs-u201)"
    ),
)
@click.option("--json", "as_json", is_flag=True, help="Emit JSON (for agent / cron)")
def jungle_autoloop_cmd(
    market: str,
    batch_size: int,
    seed: int,
    dry_run: bool,
    ledger_root: Path | None,
    n_jobs: int,
    as_json: bool,
) -> None:
    """Jungle cron 入口:proposer → run_queue → ledger → 失败变异再提(一轮无人值守)。

    不绕过闸门;n_trials = 本轮 campaign 规模。``--dry-run`` 只规划不落账。
    ``--n-jobs`` 是 ``run_queue`` 的执行档位(loky 进程),不改判决路径——本环把整轮候选压在
    同一个 family 下,但 run_queue 的账本计费段(family_history 读账+DSR 闸+落账)永远串行、
    按队列序在主进程执行,与 --n-jobs 无关,所以并行不会少计累计 DSR(qs-u201 根修)。
    Related: qs-1xb (zoo Prefect) / qs-g6c (RD-Agent) — 不在本命令范围。
    """
    import json as _json

    from quant.experiment.alpha_queue import SameFamilyParallelError
    from quant.scheduler.flows.jungle_autoloop import DEFAULT_LEDGER, jungle_autoloop_flow

    try:
        report = jungle_autoloop_flow(
            market=market,
            batch_size=batch_size,
            seed=seed,
            dry_run=dry_run,
            ledger_root=ledger_root or DEFAULT_LEDGER,
            n_jobs=n_jobs,
        )
    except SameFamilyParallelError as exc:
        # qs-u201: never raised by run_queue anymore (the real fix removed the reason this
        # existed) — kept as defensive rendering only, so IF anything ever raises this
        # specific type again it surfaces as a clean CLI error, not a traceback.
        raise click.ClickException(str(exc)) from exc
    if as_json:
        click.echo(
            _json.dumps(
                {
                    "dry_run": report.dry_run,
                    "n_trials": report.n_trials,
                    "n_proposed": len(report.proposed),
                    "n_gated": len(report.gated),
                    "n_mutated": len(report.mutated),
                    "n_re_gated": len(report.re_gated),
                    "summary": report.summary_line(),
                    "formulas_proposed": [a.formula for a in report.proposed],
                    "formulas_mutated": [a.formula for a in report.mutated],
                },
                ensure_ascii=False,
            )
        )
        return
    click.echo(report.summary_line())
    for a in report.proposed:
        click.echo(f"  propose: {a.formula}")
    for a in report.mutated:
        click.echo(f"  mutate:  {a.formula}")
    for r in (*report.gated, *report.re_gated):
        click.echo(f"  gate:    {r.exp_id} {r.verdict} sharpe={r.sharpe:.3f}")


@cli.command("experiment")
@click.option("--lookback", default=252, show_default=True, help="Momentum formation window (bars)")
@click.option(
    "--holding", default=21, show_default=True, help="Holding period (bars); sets embargo"
)
@click.option(
    "--top-frac", default=0.25, show_default=True, help="Long the top fraction by momentum"
)
def experiment(lookback: int, holding: int, top_frac: float) -> None:
    """Run a 12-1 cross-sectional momentum signal through the experiment chokepoint.

    Loads the us.stock baseline from the local vendor cache (no network), builds a causal
    long-only top-fraction momentum book, runs it through ``run_experiment`` (gates +
    purged/embargo OOS), and prints the freqtrade-style report.
    """
    import tempfile

    import numpy as np

    from quant.backtest.report import format_report
    from quant.experiment.harness import run_experiment

    panels = _load_us_stock_panels()
    close = panels["close"]
    # Keep the skip strictly inside the formation window for tiny lookbacks.
    skip = min(_MOM_SKIP, max(int(lookback) - 1, 1))

    def signal_fn(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        c = b["close"]
        mom = c.shift(skip) / c.shift(int(lookback)) - 1.0  # causal 12-1 formation return
        rank = mom.rank(axis=1, ascending=False)
        k = (mom.notna().sum(axis=1) * top_frac).round().clip(lower=1)
        sel = rank.le(k, axis=0).astype(float)
        return sel.div(sel.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)

    ledger_root = Path(tempfile.mkdtemp(prefix="quant_experiment_"))
    result = run_experiment(
        signal_fn,
        {"close": close},
        family="cli_momentum",
        lookback=int(lookback),
        holding=int(holding),
        n_trials=1,
        ledger_root=ledger_root,
    )
    click.echo(format_report(result))


@cli.command("book")
@click.option("--window", default=252, show_default=True, help="Trailing window for allocation")
@click.option(
    "--max-weight", default=0.5, show_default=True, help="Per-pod capital concentration cap"
)
@click.option("--ledger", default=None, help="Optional ledger root to record the book's verdict")
def book(window: int, max_weight: float, ledger: str | None) -> None:
    """Run a Citadel-style pod book on the local us.stock baseline cache (no network).

    Builds three causal sleeves (low-vol / momentum / reversal) from the us.stock close panel,
    market-neutralizes each (``beta_hedge`` vs the equal-weight market), allocates them into a
    book (two-tier risk + dynamic + de-correlated + concentration-capped capital), and gates the
    combined book (deflated-Sharpe + diversification). Prints the verdict and each gate.
    """
    from quant.experiment import gate_book
    from quant.portfolio import beta_hedge

    close = _load_us_stock_panels()["close"]
    rets = close.pct_change(fill_method=None)
    market = rets.mean(axis=1)  # equal-weight market proxy to neutralize against

    def _sleeve(weights: pd.DataFrame) -> pd.Series:
        w = weights.div(weights.abs().sum(axis=1), axis=0).fillna(0.0)
        return (w.shift(1) * rets).sum(axis=1, min_count=1)

    inv_vol = 1.0 / rets.rolling(63, min_periods=63).std()
    mom = (close.shift(21) / close.shift(252) - 1.0).rank(axis=1, pct=True)
    rev = (-rets.rolling(5, min_periods=5).sum()).rank(axis=1, pct=True)
    raw = {
        "low_vol": _sleeve(inv_vol),
        "momentum": _sleeve((mom >= 0.5).astype(float)),
        "reversal": _sleeve((rev >= 0.5).astype(float)),
    }
    hedged = {k: beta_hedge(v, market, window=252) for k, v in raw.items()}
    res = gate_book(
        hedged,
        n_trials=3,
        window=int(window),
        decorrelate=True,
        max_weight=float(max_weight),
        family="cli_book",
        ledger_root=Path(ledger) if ledger else None,
    )
    click.echo(
        f"BOOK verdict: {res.verdict}  (Sharpe {res.sharpe:+.2f}, "
        f"div_ratio {res.detail['div_ratio']:.2f})"
    )
    for g in res.gates:
        click.echo(f"  gate {g.name:16s}: {g.severity.value:4s} - {g.message}")


@cli.command("replay-decisions")
@click.option(
    "--book", "book_name", required=True, help="a name in quant.papertrack.books.BOOK_REGISTRY"
)
@click.option(
    "--against",
    default=None,
    help='compare against "golden" (research/golden/decisions/<book>.jsonl, same panel window '
    "gen_golden_decisions.py used) or a path to a previously-written decision-sequence jsonl "
    "file (built from your own --start/--end -- the fingerprint check rejects a mismatch)",
)
@click.option(
    "--out", type=click.Path(path_type=Path), default=None, help="write the replayed sequence here"
)
@click.option(
    "--start",
    default=None,
    help="YYYY-MM-DD (default: full local baseline history); ignored with --against golden",
)
@click.option(
    "--end", default=None, help="YYYY-MM-DD (default: now); ignored with --against golden"
)
@click.option("--weight-atol", type=float, default=0.0, show_default=True)
def replay_decisions_cmd(
    book_name: str,
    against: str | None,
    out: Path | None,
    start: str | None,
    end: str | None,
    weight_atol: float,
) -> None:
    """Replay a registered book's decision sequence; diff it against a golden/file (qs-x8s7).

    This is the evidence tool the qs-jao4 / qs-wnok / qs-df69 execution-layer refactors are
    gated on: same BookSpec, same panel -> the decision sequence (timestamp, target weights)
    must match bit-for-bit. Returns are never compared -- two wrong executions can average to
    the same P&L, they cannot both replay to the same decisions by accident. Exits non-zero and
    prints the first divergence on any mismatch.
    """
    from quant.experiment.replay_decisions import PanelFingerprintMismatchError
    from quant.experiment.replay_decisions import diff_sequences as _diff_sequences
    from quant.experiment.replay_decisions import read_jsonl as _read_jsonl
    from quant.experiment.replay_decisions import replay_decisions as _replay_decisions
    from quant.experiment.replay_decisions import write_jsonl as _write_jsonl
    from quant.papertrack.books import BOOK_REGISTRY

    if book_name not in BOOK_REGISTRY:
        raise click.ClickException(
            f"unknown book {book_name!r} — registered: {sorted(BOOK_REGISTRY)}"
        )
    spec = BOOK_REGISTRY[book_name]()

    against_path: Path | None
    if against == "golden":
        from quant.papertrack.golden_decisions import golden_path, replay_for_golden

        fresh = replay_for_golden(book_name)
        against_path = golden_path(book_name)
    else:
        from quant.data.storage.csv_store import CsvBarStore
        from quant.papertrack.track import load_field_panels

        start_dt = _parse_date(start) if start else datetime(2000, 1, 1, tzinfo=UTC)
        end_dt = _parse_date(end) if end else datetime.now(UTC)
        panel = load_field_panels(spec, start_dt, end_dt, CsvBarStore())
        fresh = _replay_decisions(spec, panel)
        against_path = Path(against) if against else None

    if out is not None:
        _write_jsonl(fresh, out)
        click.echo(f"wrote {out} ({len(fresh.decisions)} decisions)")

    if against_path is None:
        click.echo(f"{book_name}: replayed {len(fresh.decisions)} decisions (no --against given)")
        return

    baseline = _read_jsonl(against_path)
    try:
        diff = _diff_sequences(baseline, fresh, weight_atol=weight_atol)
    except PanelFingerprintMismatchError as exc:
        raise click.ClickException(str(exc)) from exc

    if diff.ok:
        click.echo(f"{book_name}: matches {against_path} ({len(fresh.decisions)} decisions)")
        return
    click.echo(f"{book_name}: DIVERGED from {against_path} — {diff.kind.value}")
    click.echo(f"  {diff.detail}")
    if diff.first_divergence_moment is not None:
        click.echo(
            f"  first divergence: {diff.first_divergence_moment} / {diff.first_divergence_field}"
        )
        click.echo(f"  a (baseline): {diff.weights_a}")
        click.echo(f"  b (fresh):    {diff.weights_b}")
        click.echo(f"  max_abs_deviation: {diff.max_abs_deviation}")
    sys.exit(1)


@cli.command("shadow-diff")
@click.option("--shadow", "shadow_path", required=True, type=click.Path(path_type=Path))
@click.option("--replay", "replay_path", required=True, type=click.Path(path_type=Path))
@click.option(
    "--weight-atol",
    type=float,
    default=1e-9,
    show_default=True,
    help="see quant.experiment.replay_decisions.diff_shadow_replay's docstring for why this "
    "default is non-zero, unlike replay-decisions' own --weight-atol",
)
def shadow_diff_cmd(shadow_path: Path, replay_path: Path, weight_atol: float) -> None:
    """Divergence-rate REPORT between a shadow-recorded decision sequence and an offline replay
    of the same book/window (qs-x7u0, the design spec's §4B).

    ``--shadow`` is a jsonl written by
    :class:`~quant.experiment.replay_decisions.DecisionRecorder` (see
    ``quant.papertrack.shadow.build_shadow_node``'s docstring for the manual runbook that
    produces one). ``--replay`` is a jsonl produced by ``quant replay-decisions --out`` covering
    (nominally) the same book and session.

    Unlike ``replay-decisions``, this command NEVER exits non-zero on a divergence and prints no
    "DIVERGED" verdict: a shadow run only proves consistency on the timepoints it happens to
    share with the replay (see the design spec's §5 "necessary, not sufficient" framing, and
    ``diff_shadow_replay``'s own docstring for the two concrete reasons the moment sets routinely
    differ even when nothing is wrong). The report is for a human to read, not a gate to pass.
    """
    from quant.experiment.replay_decisions import diff_shadow_replay, read_jsonl

    shadow = read_jsonl(shadow_path)
    replay = read_jsonl(replay_path)
    try:
        report = diff_shadow_replay(shadow, replay, weight_atol=weight_atol)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc

    click.echo(f"{report.book}: shadow={shadow_path} replay={replay_path}")
    click.echo(
        f"  matched {report.matched} timepoints; {len(report.divergences)} diverged "
        f"({report.divergence_rate:.2%})"
    )
    click.echo(
        f"  only in shadow: {len(report.only_in_shadow)}; only in replay: "
        f"{len(report.only_in_replay)}"
    )
    for d in report.divergences:
        click.echo(f"  {d.moment_utc} / {d.mark_field}: max_abs_deviation={d.max_abs_deviation}")
        click.echo(f"    shadow: {d.shadow_weights}")
        click.echo(f"    replay: {d.replay_weights}")


@cli.command("factor-report")
@click.option("--lookback", default=252, show_default=True, help="Momentum formation window (bars)")
@click.option(
    "--fit",
    type=click.Choice(["ols", "gls"]),
    default="ols",
    show_default=True,
    help="Risk-model fit",
)
@click.option(
    "--ensemble/--no-ensemble",
    default=False,
    show_default=True,
    help="Also blend momentum+reversal (F2) and print the optimizer's neutral target book",
)
def factor_report(lookback: int, fit: str, ensemble: bool) -> None:
    """The Citadel risk layer (F1-F5) on the local us.stock baseline cache (no network).

    Builds style/sector exposures + a factor risk model, factor-neutralizes a 12-1 momentum
    L/S book, and reports: PnL attribution (factor vs specific), deployability (capacity /
    turnover / decay), and whether a transient factor is hiding in the residuals. With
    ``--ensemble``, additionally blends momentum+reversal into one book (F2, causal
    min-variance) and prints the constrained optimizer's factor/dollar-neutral target weights.
    """
    import numpy as np

    from quant.data.liquidity import dollar_volume
    from quant.data.reference import us_static_reference
    from quant.experiment.capacity import annual_turnover, capacity_usd, decay_gate, sharpe_decay
    from quant.model.ensemble import signal_returns
    from quant.risk import (
        FactorModel,
        attribute_pnl,
        factor_neutralize,
        propose_transient_factor,
    )
    from quant.risk.market import market_exposures

    panels = _load_us_stock_panels()
    close = panels["close"]
    volume = panels.get("volume")
    returns = close.pct_change(fill_method=None)
    skip = min(_MOM_SKIP, max(int(lookback) - 1, 1))

    # Enriched F1 model: the market's configured style windows + market intercept, plus the
    # real size + industry exposures from the committed US static shares/GICS reference (the
    # capability shipped in #202 — the report now actually uses the fuller ruler).
    shares, sector_map = us_static_reference(close.columns)
    exposures = market_exposures(
        "us.stock",
        close,
        volume=volume,
        shares_outstanding=shares if not shares.empty else None,
        sector_map=sector_map or None,
    )
    fm = FactorModel.fit(returns, exposures, method=fit)
    click.echo(
        f"universe {close.shape[1]} names, {close.index[0].date()} -> {close.index[-1].date()}"
    )
    n_sectors = sum(1 for f in fm.factor_names if f.startswith("sector_"))
    has_size = "size" in fm.factor_names
    click.echo(
        f"risk model ({fit}): {len(fm.factor_names)} factors "
        f"(size={'yes' if has_size else 'no'}, industries={n_sectors})"
    )
    click.echo(f"  factors = {fm.factor_names}\n")

    # 12-1 momentum, dollar-neutral top/bottom quintile L/S.
    mom = close.shift(skip) / close.shift(int(lookback)) - 1.0
    k = (mom.notna().sum(axis=1) * 0.2).round().clip(lower=1)
    hi = mom.rank(axis=1, ascending=False).le(k, axis=0).astype(float)
    lo = mom.rank(axis=1, ascending=True).le(k, axis=0).astype(float)
    book = (hi - lo) / 2.0
    book = book.div(book.abs().sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    neutral = factor_neutralize(exposures)(book, {"close": close})

    attr = attribute_pnl(neutral, returns, fm).summary()
    click.echo("PnL attribution (factor-neutral momentum book):")
    click.echo(
        f"  factor {attr['factor']:+.3f} | specific {attr['specific']:+.3f} | total {attr['total']:+.3f}"
    )
    click.echo(f"  factor share = {attr['factor_share']:.1%} (lower = purer stock-picking)\n")

    r = signal_returns({"b": neutral}, returns)["b"]
    dk = sharpe_decay(r)
    click.echo("deployability:")
    click.echo(f"  annual one-way turnover = {annual_turnover(neutral):.1f}x")
    if volume is not None:
        adv = dollar_volume(close, volume).rolling(60).mean()
        click.echo(f"  capacity @10% ADV       = ${capacity_usd(neutral, adv):,.0f}")
    click.echo(
        f"  Sharpe decay {dk['first_half_sharpe']:+.2f} -> {dk['second_half_sharpe']:+.2f}"
        f"  gate={decay_gate(r).severity.value}\n"
    )

    tf = propose_transient_factor(returns, fm, name="regime")
    if tf is None:
        click.echo("transient factor: none admitted (no persistent residual driver OOS)")
    else:
        click.echo(
            f"transient factor 'regime': OOS explained {tf.oos_explained:.1%} "
            f"vs baseline {tf.baseline:.1%}"
        )

    if ensemble:
        from typing import cast

        from quant.reports import ensemble_lab

        ens = ensemble_lab(close, volume=volume, lookback=int(lookback))
        eq = cast("pd.DataFrame", ens["equity"])
        click.echo("\nF2 ensemble (momentum + reversal, causal min-variance blend):")
        for col in eq.columns:
            click.echo(f"  {col:<14} cumulative return {eq[col].iloc[-1] - 1.0:+.1%}")
        tw = cast("pd.Series", ens["target_weights"])
        top = tw.reindex(tw.abs().sort_values(ascending=False).head(10).index)
        click.echo("\noptimizer target book (latest date, factor+dollar neutral, |w|<=5%):")
        for name_, w_ in top.items():
            click.echo(f"  {name_:<8} {w_:+.3f}")
        click.echo(f"  sum(w) = {tw.sum():+.4f}   gross = {tw.abs().sum():.2f}")

    # P7 predicted-vs-realized risk calibration (research/backlog/risk.md): rolling, causal
    # refit of the same risk model against the momentum book above, ratio should hover ~1.0.
    from typing import cast

    from quant.risk.calibration import calibration_summary, predicted_vs_realized

    calib_window = 21
    calib = predicted_vs_realized(
        returns, exposures, neutral, window=calib_window, min_train=252, method=fit
    )
    calib_summary = calibration_summary(calib)
    n_periods = cast("int", calib_summary["n_periods"])
    click.echo("\npredicted-vs-realized risk calibration (rolling, causal refit):")
    if n_periods == 0:
        click.echo("  not enough history for a rolling calibration check")
    else:
        median_ratio = cast("float", calib_summary["median_ratio"])
        n_outside = cast("int", calib_summary["n_outside_band"])
        frac_outside = cast("float", calib_summary["frac_outside_band"])
        lo_band, hi_band = cast("tuple[float, float]", calib_summary["band"])
        click.echo(
            f"  {n_periods} rolling {calib_window}-bar periods, median ratio "
            f"(realized/predicted vol) = {median_ratio:.2f}"
        )
        click.echo(
            f"  {n_outside}/{n_periods} periods outside [{lo_band:.1f}, {hi_band:.1f}] band "
            f"({frac_outside:.1%}) — systematic drift flags a miscalibrated / "
            "missing-factor risk model"
        )


@cli.command("macro")
@click.option(
    "--root",
    default="market_data/macro",
    show_default=True,
    help=(
        "Macro CSV store root. A RELATIVE path is anchored at the REPO ROOT, not at the current "
        "directory (qs-e1nu.31); pass an absolute path to read a store outside the repo."
    ),
)
def macro_cmd(root: str) -> None:
    """List the macro-series catalog and the committed local coverage of each."""
    from quant.data.macro.catalog import SERIES
    from quant.data.macro.store import MacroStore

    store = MacroStore(root=root)
    click.echo(f"{'series':9} {'kind':6} {'eodhd':16} {'coverage':25} description")
    for sid, meta in SERIES.items():
        lo, hi = store.coverage(sid)
        span = f"{lo.date()} -> {hi.date()}" if lo is not None and hi is not None else "(none)"
        click.echo(f"{sid:9} {meta.kind:6} {meta.eodhd!s:16} {span:25} {meta.description}")


@cli.command("macro-ingest")
@click.option("--symbol", "-s", "series_id", required=True, help="canonical series id, e.g. UST10Y")
@click.option("--start", required=True, help="YYYY-MM-DD")
@click.option("--end", default=None, help="YYYY-MM-DD (default: now)")
@click.option(
    "--root",
    default="market_data/macro",
    show_default=True,
    help=(
        "Macro CSV store root. A RELATIVE path is anchored at the REPO ROOT, not at the current "
        "directory (qs-e1nu.31), and this command WRITES — so `--root scratch` seeds "
        "<repo>/scratch, which is not gitignored. Pass an absolute path to stage outside the repo."
    ),
)
def macro_ingest_cmd(series_id: str, start: str, end: str | None, root: str) -> None:
    """Cache-first fetch of one macro series (EODHD primary, Yahoo fallback) into the store."""
    from quant.data.macro.catalog import SERIES
    from quant.data.macro.store import MacroStore

    if series_id not in SERIES:
        raise click.ClickException(f"unknown series {series_id!r}; known: {sorted(SERIES)}")
    df = load_macro(
        [series_id],
        _parse_date(start),
        _parse_date(end) if end else None,
        store=MacroStore(root=root),
    )
    if df.empty:
        click.echo(f"{series_id}: no data (check EODHD_API_KEY / connectivity)")
        return
    click.echo(
        f"{series_id}: {len(df)} rows {df['date'].min().date()} -> {df['date'].max().date()}"
    )


@cli.command("data-health")
@click.option(
    "--symbol",
    "-s",
    "symbols",
    multiple=True,
    help="filter, repeatable; full form (us.stock.AAPL) or bare code (AAPL)",
)
@click.option("--root", default=None, help="bar-store root (default: the local baseline cache)")
@click.option("--timeframe", "-t", default="1d", show_default=True)
def data_health_cmd(symbols: tuple[str, ...], root: str | None, timeframe: str) -> None:
    """Store-wide data health: audit_bars + schema/scale drift over the baseline cache.

    Prints one line per symbol (verdict + first failing check) and exits 1 if any
    symbol FAILs. Reads only what the store holds locally — no network.
    """
    from quant.data.health import health_report
    from quant.data.storage.csv_store import CsvBarStore

    store = CsvBarStore(root=root)
    selected: list[str] | None = None
    if symbols:
        known = store.symbols()
        selected = []
        for f in symbols:
            if "." in f:
                selected.append(f)
            else:
                matches = [s for s in known if s.rsplit(".", 1)[-1].upper() == f.upper()]
                if not matches:
                    raise click.ClickException(
                        f"no symbol matching {f!r} in store (known: {known})"
                    )
                selected.extend(matches)
    rep = health_report(store, symbols=selected, timeframe=timeframe)
    if not rep.results:
        raise click.ClickException(f"no bars found under {store.root}")
    click.echo(rep.format())
    if not rep.ok:
        sys.exit(1)


@cli.command("eodhd-health")
@click.option(
    "--root",
    required=True,
    help="the EODHD archive root (the same --root the archiver writes to)",
)
@click.option("--source", default="eodhd", show_default=True, help="contract source to audit")
@click.option(
    "--apply-repairs",
    is_flag=True,
    help="apply the cheap safe repairs (delete empty/corrupt parquet + clear checkpoints)",
)
@click.option(
    "--deep",
    is_flag=True,
    help="also open a sample of parquet files per zone to catch non-empty corruption",
)
@click.option("--json", "as_json", is_flag=True, help="emit the report as JSON")
def eodhd_health_cmd(
    root: str, source: str, apply_repairs: bool, deep: bool, as_json: bool
) -> None:
    """Audit the EODHD raw archive's _state (manifest/done/failures) vs its contracts.

    The cron half of the data lake: per-axis freshness vs each contract's SLA, recorded
    fetch failures, missing / zero-byte / corrupt manifested files, and done↔manifest
    divergence — then cheap, idempotent repairs. Safe off-fornax (degrades if no _state).
    Exits 1 on any CRITICAL problem. Complements the offline ``data-contracts`` catalog
    and the ``data_contract_scan.py`` reality-vs-contract sample.
    """
    import json as _json

    from quant.data.archive_health import run_health_check

    report = run_health_check(root, source=source, apply_repairs=apply_repairs, deep=deep)
    if as_json:
        click.echo(_json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        click.echo(report.format())
    if report.critical:
        sys.exit(1)


@cli.command("data-contracts")
@click.option("--id", "contract_id", default=None, help="show one contract's full detail")
@click.option("--json", "as_json", is_flag=True, help="emit the catalog as JSON (agent-readable)")
def data_contracts_cmd(contract_id: str | None, as_json: bool) -> None:
    """The data catalog: every dataset's declared contract (schema/coverage/PIT/freshness).

    This is the one artifact to read to know each dataset's preassumptions. Pure
    declaration — no data access. Reality-vs-contract health is a separate scan
    (``scripts/data_contract_scan.py`` on fornax). See docs/deep/data-governance.md.
    """
    import json as _json

    from quant.data.contract import load_catalog

    catalog = load_catalog()
    if not catalog:
        raise click.ClickException("no contracts under config/data_contracts/")

    if contract_id is not None:
        c = catalog.get(contract_id)
        if c is None:
            raise click.ClickException(
                f"unknown contract {contract_id!r} (known: {', '.join(sorted(catalog))})"
            )
        click.echo(_json.dumps(c.to_dict(), ensure_ascii=False, indent=2))
        return

    if as_json:
        click.echo(
            _json.dumps(
                {cid: c.to_dict() for cid, c in catalog.items()}, ensure_ascii=False, indent=2
            )
        )
        return

    click.echo(f"data catalog — {len(catalog)} contracts (config/data_contracts/)\n")
    header = f"{'id':<22} {'source':<11} {'stage':<6} {'PIT':<4} {'SLA':<5} coverage"
    click.echo(header)
    click.echo("-" * len(header))
    for cid, c in sorted(catalog.items()):
        sla = str(c.freshness_sla_days) if c.freshness_sla_days is not None else "—"
        span = f"{c.coverage.get('start', '?')} → {c.coverage.get('end', '?')}"
        click.echo(
            f"{cid:<22} {c.source:<11} {c.stage:<6} {'yes' if c.pit else 'no':<4} {sla:<5} {span}"
        )


@cli.command("warehouse-report")
@click.option(
    "--inventory",
    "inventory_path",
    default=None,
    help="fornax inventory JSON (dump: scripts/eodhd_archive.py --inventory). "
    "Omit off-host for the declared-only view.",
)
@click.option(
    "--out",
    "out_path",
    default=None,
    help="write the mkdocs page here (default: docs/deep/data-warehouse.md; '-' = stdout)",
)
@click.option("--json-out", "json_out", default=None, help="also write the machine JSON here")
@click.option("--asof", default=None, help="YYYY-MM-DD as-of (default: inventory snapshot / today)")
@click.option(
    "--cross-validation",
    "cross_validation_path",
    default=None,
    help="JSON list of domain reconcile reports (quant.data.reconcile) → 交叉验证 section",
)
def warehouse_report_cmd(
    inventory_path: str | None,
    out_path: str | None,
    json_out: str | None,
    asof: str | None,
    cross_validation_path: str | None,
) -> None:
    """动态数据仓库状态页:契约表 + 可达性 + 库存 x 市场 + 新鲜度监控 + 交叉验证。

    从 config/data_contracts/*.yaml(声明)+ 一份 fornax 库存快照(JSON)对账生成。
    离 fornax 也能跑 —— 省略 --inventory 即得「只有声明」的降级视图。重跑即刷新。
    """
    import json as _json
    from datetime import date as _date

    from quant.data.warehouse_report import DEFAULT_PAGE_PATH, generate

    asof_date = _date.fromisoformat(asof) if asof else None
    report, markdown = generate(
        inventory_path=inventory_path, asof=asof_date, cross_validation_path=cross_validation_path
    )

    if out_path == "-":
        click.echo(markdown)
    else:
        target = Path(out_path) if out_path else DEFAULT_PAGE_PATH
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(markdown, encoding="utf-8")
        click.echo(f"wrote {target}")

    if json_out:
        jt = Path(json_out)
        jt.parent.mkdir(parents=True, exist_ok=True)
        jt.write_text(_json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        click.echo(f"wrote {jt}")

    s = report["summary"]
    click.echo(
        f"contracts {s['n_contracts']} · materialized {s['n_reachable']} · "
        f"stale {s['n_stale']} · unknown {s['n_unknown']} · "
        f"inventory {'available' if report['inventory_available'] else 'UNAVAILABLE (off-host)'}"
    )


@cli.command("intraday-accumulate")
@click.option(
    "--symbol",
    "-s",
    "symbols",
    multiple=True,
    required=True,
    help="repeatable, e.g. -s crypto.spot.BTC/USDT",
)
@click.option("--timeframe", "-t", "timeframes", multiple=True, default=("5m",), show_default=True)
@click.option(
    "--lookback-days", default=None, type=int, help="override the per-timeframe request window"
)
def intraday_accumulate_cmd(
    symbols: tuple[str, ...], timeframes: tuple[str, ...], lookback_days: int | None
) -> None:
    """Forward-accumulate intraday depth into the local IntradayStore (run on a schedule)."""
    from quant.data.intraday_accumulate import accumulate

    cov = accumulate(list(symbols), list(timeframes), lookback_days=lookback_days)
    for c in cov:
        span = f"{c.start.date()} -> {c.end.date()}" if c.start and c.end else "(empty)"
        click.echo(f"  {c.symbol:24s} {c.timeframe:4s} {c.rows:>8d} bars  {span}")


@cli.command("review-sync")
@click.option("--pr", type=int, required=True, help="Pull request number")
@click.option("--repo", default=None, help="owner/name (default: gh remote)")
@click.option(
    "--inbox-root",
    type=click.Path(path_type=Path),
    default=None,
    help="inbox dir (default: .review_inbox/)",
)
@click.option("--json", "as_json", is_flag=True, help="Emit JSON for agent consumption")
@click.option(
    "--strict",
    is_flag=True,
    help="exit 1 when open findings remain (default: 0 — Bugbot must not block agents)",
)
def review_sync_cmd(
    pr: int, repo: str | None, inbox_root: Path | None, as_json: bool, strict: bool
) -> None:
    """Pull Bugbot/human/CI review activity into the cross-agent inbox + action plan.

    Closes the ``subscribe_pr_activity`` gap: any coding agent (Cursor Cloud,
    Claude Code, fornax) can re-sync the same PR and continue fixing.
    Merge policy: repo CI only — Bugbot is advisory.
    """
    from quant.review.__main__ import main as review_main

    argv = ["sync", "--pr", str(pr)]
    if repo:
        argv.extend(["--repo", repo])
    if inbox_root is not None:
        argv.extend(["--inbox-root", str(inbox_root)])
    if as_json:
        argv.append("--json")
    if strict:
        argv.append("--strict")
    raise SystemExit(review_main(argv))


@cli.command("review-inbox")
@click.option("--pr", type=int, required=True)
@click.option("--inbox-root", type=click.Path(path_type=Path), default=None)
@click.option("--json", "as_json", is_flag=True)
def review_inbox_cmd(pr: int, inbox_root: Path | None, as_json: bool) -> None:
    """Read the persisted review inbox for a PR (cross-platform agent handoff)."""
    from quant.review.__main__ import main as review_main

    argv = ["inbox", "--pr", str(pr)]
    if inbox_root is not None:
        argv.extend(["--inbox-root", str(inbox_root)])
    if as_json:
        argv.append("--json")
    raise SystemExit(review_main(argv))


@cli.command("review-rubric")
@click.option(
    "--changed-file",
    "changed",
    multiple=True,
    help="path relative to repo root (repeatable)",
)
@click.option("--root", type=click.Path(path_type=Path), default=Path("."))
@click.option("--pr", type=int, default=0)
@click.option("--json", "as_json", is_flag=True)
def review_rubric_cmd(changed: tuple[str, ...], root: Path, pr: int, as_json: bool) -> None:
    """Local structural rubric for new modules (design/tests/docs/changelog/coupling)."""
    from quant.review.__main__ import main as review_main

    argv = ["rubric", "--root", str(root), "--pr", str(pr)]
    for path in changed:
        argv.extend(["--changed-file", path])
    if as_json:
        argv.append("--json")
    raise SystemExit(review_main(argv))


@cli.command("review-merge-gate")
@click.option("--pr", type=int, required=True)
@click.option("--repo", default=None, help="owner/name (default: gh remote)")
@click.option("--json", "as_json", is_flag=True)
def review_merge_gate_cmd(pr: int, repo: str | None, as_json: bool) -> None:
    """Repo-CI merge gate — ignores Cursor Bugbot (usage limits must never block merge)."""
    from quant.review.__main__ import main as review_main

    argv = ["merge-gate", "--pr", str(pr)]
    if repo:
        argv.extend(["--repo", repo])
    if as_json:
        argv.append("--json")
    raise SystemExit(review_main(argv))


@cli.command("review-check-guard")
@click.option("--pr", type=int, required=True)
@click.option("--repo", default=None, help="owner/name (default: gh remote)")
@click.option(
    "--check",
    "expected",
    multiple=True,
    help='expected check-run name (repeatable; default "lint · type · test")',
)
@click.option("--timeout-minutes", type=float, default=10.0, show_default=True)
@click.option("--poll-seconds", type=float, default=20.0, show_default=True)
@click.option("--json", "as_json", is_flag=True)
def review_check_guard_cmd(
    pr: int,
    repo: str | None,
    expected: tuple[str, ...],
    timeout_minutes: float,
    poll_seconds: float,
    as_json: bool,
) -> None:
    """Alert if the expected check-suite never appears within a timeout (qs-cdk7).

    Distinguishes never-dispatched (real CI-infra alert, exit 1) from still-pending
    (exit 0) from conflicting/dirty (exit 2, rebase first) — see
    ``quant.review.check_guard``. "CI was never scheduled" looks identical to "CI
    hasn't started yet" in the GitHub UI; this closes that gap.
    """
    from quant.review.__main__ import main as review_main

    argv = ["check-guard", "--pr", str(pr)]
    if repo:
        argv.extend(["--repo", repo])
    for name in expected:
        argv.extend(["--check", name])
    argv.extend(["--timeout-minutes", str(timeout_minutes)])
    argv.extend(["--poll-seconds", str(poll_seconds)])
    if as_json:
        argv.append("--json")
    raise SystemExit(review_main(argv))


@cli.group("openbb")
def openbb_group() -> None:
    """OpenBB ODP facade — probe / discovery (never the warehouse SoT)."""


@openbb_group.command("probe")
@click.option(
    "--snapshot",
    default=None,
    type=click.Path(exists=True, dir_okay=False),
    help="offline JSON snapshot of providers (no OpenBB install / network)",
)
def openbb_probe_cmd(snapshot: str | None) -> None:
    """Print OpenBB provider coverage (modality discovery). Offline with --snapshot."""
    import json as _json
    from pathlib import Path

    from quant.data.openbb.client import OpenBBUnavailableError
    from quant.data.openbb.probe import coverage_report

    snap = None
    if snapshot is not None:
        snap = _json.loads(Path(snapshot).read_text(encoding="utf-8"))
    try:
        report = coverage_report(snapshot=snap)
    except OpenBBUnavailableError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(_json.dumps(report, indent=2, default=str))


@cli.command("kill")
@click.option(
    "--flatten",
    "flatten",
    is_flag=True,
    help="Also close every position (reduce-only MARKET orders) after canceling open "
    "orders. Default is cancel-only.",
)
@click.option(
    "--yes",
    "confirmed",
    is_flag=True,
    help="Required together with --flatten: explicit confirmation for a real position close.",
)
@click.option("--json", "as_json", is_flag=True, help="Emit a machine-readable JSON report")
@click.option(
    "--trade-db-path",
    "trade_db_path",
    default=None,
    type=click.Path(dir_okay=False),
    help="Journal --flatten's closing orders to this TradeDB sqlite file under "
    "book='kill' (qs-offm), so a kill-triggered fill shows up in the same audit "
    "trail as a book's normal orders instead of only in this command's own log. "
    "Optional; cancel-only mode ignores it (cancel creates no new order to journal).",
)
def kill(flatten: bool, confirmed: bool, as_json: bool, trade_db_path: str | None) -> None:
    """Kill switch: cancel every open order (and, with --flatten, close every position)
    on every configured broker — an entry point independent of Prefect/daily_flow/
    LiveEngine, so a jammed scheduler process cannot make this command unable to run
    (qs-nl2f, closing qs-p8js Q1/Q2).

    \b
    Scope and honest limits:
    - This is a python-level loop over BrokerRouter.cancel_all()/flatten_all() —
      best-effort PER BROKER, not an atomic cross-venue transaction: one broker
      erroring never stops the sweep on the others, and every per-order failure is
      reported, never silently swallowed.
    - NOT a true out-of-band channel: it shares the same network/API keys a stuck
      scheduler would also be using. Its value is process independence, not network
      independence — a real network partition or revoked key needs an exchange-side
      manual runbook, not another in-process "second connection" (that was evaluated
      and deliberately rejected — see qs-p8js's notes).
    - The Nautilus TradingNode/IBKR shell (execution/ib_node.py) is a SEPARATE
      process/message-bus and is never reachable from here — always reported below
      as an uncovered venue rather than silently treated as swept.
    - --flatten's closing MARKET orders bypass RiskManager.check / LiveEngine
      entirely and submit straight to each broker: exit paths stay open through
      REDUCING and HALTED alike (qs-cyre / PR #591) — a kill switch must never be
      blocked by the very gates it exists to escape.
    """
    if flatten and not confirmed:
        raise click.ClickException(
            "--flatten closes real positions with MARKET orders — pass --yes to confirm"
        )

    from quant.execution.broker_factory import UNCOVERED_KILL_VENUES, build_kill_router

    router = build_kill_router()
    if flatten:
        trade_db = None
        if trade_db_path is not None:
            from quant.execution.trade_db import TradeDB

            trade_db = TradeDB(trade_db_path)
        sweep = router.flatten_all(trade_db=trade_db)
        legs = [("cancel", sweep.cancel), ("flatten", sweep.flatten)]
        ok = sweep.ok
    else:
        cancel_results = router.cancel_all()
        legs = [("cancel", cancel_results)]
        ok = all(r.ok for r in cancel_results)

    if as_json:
        import json as _json

        payload: dict[str, object] = {
            leg_name: [
                {
                    "broker": r.broker,
                    "attempted": r.attempted,
                    "succeeded": r.succeeded,
                    "failed": [{"target": t, "error": e} for t, e in r.failed],
                    "error": r.error,
                    "ok": r.ok,
                }
                for r in results
            ]
            for leg_name, results in legs
        }
        payload["uncovered_venues"] = list(UNCOVERED_KILL_VENUES)
        payload["ok"] = ok
        click.echo(_json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        click.echo(f"quant kill: {'cancel+flatten' if flatten else 'cancel-only'}")
        for leg_name, results in legs:
            click.echo(f"[{leg_name}]")
            for r in results:
                if r.error is not None:
                    click.echo(f"  {r.broker}: ERROR discovering targets — {r.error}")
                    continue
                click.echo(
                    f"  {r.broker}: attempted={r.attempted} "
                    f"succeeded={len(r.succeeded)} failed={len(r.failed)}"
                )
                for target, err in r.failed:
                    click.echo(f"    FAILED {target}: {err}")
        click.echo("uncovered venues (not reachable from this process):")
        for v in UNCOVERED_KILL_VENUES:
            click.echo(f"  - {v}")

    if not ok:
        sys.exit(1)


def main() -> None:
    cli(standalone_mode=True)


if __name__ == "__main__":
    main()


@cli.command("allweather")
@click.option(
    "--store",
    "store_root",
    default=None,
    help="FactorReturnStore root (default: market_data/factors)",
)
@click.option(
    "--markets",
    default="us,cn,fx",
    show_default=True,
    help="Comma-separated market shorthands (us/cn/fx/crypto) to pool. crypto history "
    "starts 2018 and truncates the pooled complete-row panel — add it deliberately "
    "with a smaller --min-train.",
)
@click.option(
    "--min-train",
    default=96,
    show_default=True,
    help="Min training months (pooled multi-market panels are history-bound; raise it "
    "for single-market runs with deep history)",
)
@click.option(
    "--exclude",
    default="",
    help="Comma-separated factor ids to drop BEFORE the complete-row filter "
    "(a short-history factor would otherwise truncate the pooled panel)",
)
@click.option("--json", "as_json", is_flag=True, help="Emit machine-readable JSON")
def allweather(
    store_root: str | None, markets: str, min_train: int, exclude: str, as_json: bool
) -> None:
    """全天候因子择时书:标准化因子库 -> 三层收缩择时 -> 目标权重 + λ 风控仪表盘.

    Pools every store-resident factor of the chosen markets into one shrinkage-timed
    book (Lehnherr-Mehta-Nagel 2025), prints the OOS evidence (gross/net Sharpe vs
    static / equal-weight / un-shrunk), the λ stability diagnosis (an ex-ante
    do-not-deploy signal), and the deployable next-period target book (gross = 1).
    """
    import json as _json

    from quant.data.factors.store import FactorReturnStore
    from quant.factortiming.allweather import (
        AllWeatherConfig,
        load_factor_library,
        run_allweather,
    )

    shorthand = {
        "us": "us.stock",
        "cn": "cn.stock",
        "fx": "fx.spot",
        "crypto": "crypto.spot",
    }
    try:
        chosen = tuple(shorthand[m.strip()] for m in markets.split(",") if m.strip())
    except KeyError as exc:
        raise click.BadParameter(f"unknown market {exc.args[0]!r}; use us/cn/fx/crypto") from exc
    store = FactorReturnStore(root=store_root) if store_root else FactorReturnStore()
    excluded = tuple(x.strip() for x in exclude.split(",") if x.strip())
    try:
        library = load_factor_library(store, markets=chosen, exclude=excluded)
        result = run_allweather(library, AllWeatherConfig(min_train=min_train))
    except ValueError as exc:
        # actionable diagnosis: the pooled complete-row panel is as short as its
        # latest-starting factor — name the culprits so --exclude can fix it.
        starts = []
        for fid in store.list_factors():
            lo, _hi = store.coverage(fid)
            if lo is not None:
                starts.append((str(lo.date()), fid))
        latest = ", ".join(f"{fid} (from {d})" for d, fid in sorted(starts, reverse=True)[:5])
        raise click.ClickException(
            f"{exc}\n  Pooled panel is only as long as its latest-starting factor. "
            f"Latest starters: {latest}.\n  Fix: --exclude <short-history ids>, drop a "
            f"market, or lower --min-train."
        ) from exc

    if as_json:
        click.echo(
            _json.dumps(
                {
                    "summary": result.summary(),
                    "target_weights": {
                        k: round(float(v), 6) for k, v in result.target_weights.items()
                    },
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return
    s = result.summary()
    click.echo(
        f"All-weather timed book — {s['n_factors']} factors, OOS {s['oos_start']} → {s['oos_end']}"
    )
    click.echo(
        f"  Sharpe: timed {s['sharpe_timed_gross']} (net {s['sharpe_timed_net']}) | "
        f"static {s['sharpe_static']} | equal-weight {s['sharpe_equal_weight']} | "
        f"naive λ=0 {s['sharpe_naive_lambda0']}"
    )
    click.echo(
        f"  turnover {s['ann_turnover_x']}x/yr | lambda_diagnosis: {s['lambda_diagnosis']} "
        f"(deploy λ={s['deploy_lambda']})"
    )
    click.echo(f"  target book (as of {s['target_asof']}, gross=1):")
    for fid, w in result.target_weights.sort_values(key=lambda x: -x.abs()).items():
        click.echo(f"    {fid:16s} {w:+.4f}")
    click.echo(f"  gross by market: {s['target_gross_by_market']}")


_DEFAULT_RESEARCH_LOOP_CKPT = Path("research/ops/research_loop.json")


class ClickPhaseRunner:
    """In-process ``quant`` CLI invoker — wraps existing click commands, no new judgment.

    Lives in ``quant.cli`` (not ``quant.experiment.research_loop``): the module-graph
    tiers spine is shell > research > signal > data, so the shell-tier CLI module may
    import the research tier, never the reverse (import-linter contract, qs-gkh/#413).
    """

    def run(self, phase: str, argv: tuple[str, ...]) -> PhaseResult:
        from click.testing import CliRunner

        from quant.experiment.research_loop import PhaseResult

        result = CliRunner().invoke(cli, list(argv), catch_exceptions=True)
        code = 0 if result.exit_code is None else int(result.exit_code)
        meta: dict[str, object] = {"phase": phase}
        if result.exception is not None:
            meta["exception"] = repr(result.exception)
        return PhaseResult(exit_code=code, stdout=result.output or "", meta=meta)


@cli.group("research-loop")
def research_loop_group() -> None:
    """研究状态机(checkpoint / HITL / 回放)——包现有 CLI,非 LangGraph 重写(qs-1yp.6)。

    漏斗:harvest → triage → propose → gate → promote → patrol。
    判决仍只走 ``run_experiment`` / ledger / ``promote``;本命令只编排与持久化。
    """


def _research_loop(checkpoint: Path) -> ResearchLoop:
    from quant.experiment.research_loop import CheckpointStore, ResearchLoop

    return ResearchLoop(store=CheckpointStore(checkpoint), runner=ClickPhaseRunner())


@research_loop_group.command("status")
@click.option(
    "--checkpoint",
    type=click.Path(path_type=Path),
    default=_DEFAULT_RESEARCH_LOOP_CKPT,
    show_default=True,
)
@click.option("--json", "as_json", is_flag=True, help="Emit checkpoint JSON")
def research_loop_status(checkpoint: Path, as_json: bool) -> None:
    """Show durable research-loop phase + status."""
    import json as _json

    loop = _research_loop(checkpoint)
    ck = loop.checkpoint()
    if as_json:
        click.echo(_json.dumps(ck.to_dict(), indent=2, ensure_ascii=False))
        return
    click.echo(
        f"research-loop[{ck.run_id}]: phase={ck.phase} status={ck.status} events={len(ck.history)}"
    )


@research_loop_group.command("tick")
@click.option(
    "--checkpoint",
    type=click.Path(path_type=Path),
    default=_DEFAULT_RESEARCH_LOOP_CKPT,
    show_default=True,
)
def research_loop_tick(checkpoint: Path) -> None:
    """Run current phase once (CLI wrap or park at HITL)."""
    from quant.experiment.research_loop import HitlRequiredError

    loop = _research_loop(checkpoint)
    try:
        ck = loop.tick()
    except HitlRequiredError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"tick → phase={ck.phase} status={ck.status}")


@research_loop_group.command("approve")
@click.option(
    "--checkpoint",
    type=click.Path(path_type=Path),
    default=_DEFAULT_RESEARCH_LOOP_CKPT,
    show_default=True,
)
@click.option("--note", default="", help="HITL note (why approved / what ran externally)")
def research_loop_approve(checkpoint: Path, note: str) -> None:
    """HITL: approve current phase and advance."""
    from quant.experiment.research_loop import HitlRequiredError

    loop = _research_loop(checkpoint)
    try:
        ck = loop.approve(note=note)
    except HitlRequiredError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"approve → phase={ck.phase} status={ck.status}")


@research_loop_group.command("replay")
@click.option(
    "--checkpoint",
    type=click.Path(path_type=Path),
    default=_DEFAULT_RESEARCH_LOOP_CKPT,
    show_default=True,
)
@click.option("--json", "as_json", is_flag=True, help="Emit history JSON")
def research_loop_replay(checkpoint: Path, as_json: bool) -> None:
    """Replay append-only phase history from the checkpoint."""
    import json as _json
    from dataclasses import asdict

    loop = _research_loop(checkpoint)
    events = loop.replay()
    if as_json:
        click.echo(_json.dumps([asdict(e) for e in events], indent=2, ensure_ascii=False))
        return
    if not events:
        click.echo("(empty history)")
        return
    for e in events:
        extra = e.note or e.stdout[:60]
        click.echo(f"{e.ts}  {e.kind:12s}  {e.phase:8s}  exit={e.exit_code}  {extra}")
