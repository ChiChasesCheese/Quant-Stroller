"""``quant.data``'s CLI surface — ingest / inspect / audit the data plane (qs-e1nu.11).

Registered into the root group by ``quant.cli``; adding a command here needs no edit
anywhere else. Two helpers are exported for the command modules of packages that sit
above the data plane (``quant.experiment``, ``quant.papertrack``, ``quant.reports``):
:func:`parse_date` and :func:`load_us_stock_panels` are the shell-tier adapters over
the data plane, so this is where they live.

Heavy imports stay inside command bodies — this module is imported lazily, but its own
import is still on the path of every ``quant`` invocation that touches data.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

import click

from quant.core.symbols import Symbol
from quant.data.ingest import is_intraday, load_bars
from quant.data.macro.ingest import load_macro

if TYPE_CHECKING:
    import pandas as pd


def load_us_stock_panels(
    root: Path | str | None = None, timeframe: str = "1d"
) -> dict[str, pd.DataFrame]:
    """Committed-baseline panels for the offline commands (shared with the dashboard).

    Thin wrapper over :func:`quant.data.baseline.load_us_stock_panels` that keeps the
    missing-data failure a ClickException. (Kept as a module-level name so tests can patch
    ``quant.data.commands.load_us_stock_panels``.)
    """
    from quant.data.baseline import load_us_stock_panels as _load

    try:
        return _load(root=root, timeframe=timeframe)
    except FileNotFoundError as exc:
        raise click.ClickException(str(exc)) from exc


def parse_date(s: str) -> datetime:
    if "T" in s or " " in s:
        dt = datetime.fromisoformat(s)
    else:
        dt = datetime.fromisoformat(s + "T00:00:00")
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt


@click.command()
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
    start_dt = parse_date(start)
    end_dt = parse_date(end) if end else None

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


@click.command()
def symbols() -> None:
    """List symbols known to DuckDB."""
    from quant.data.storage.duckdb_store import DuckDBStore

    with DuckDBStore() as store:
        rows = store.symbols()
    for r in rows:
        click.echo(r)


@click.command("show")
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


@click.command("macro")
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


@click.command("macro-ingest")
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
        parse_date(start),
        parse_date(end) if end else None,
        store=MacroStore(root=root),
    )
    if df.empty:
        click.echo(f"{series_id}: no data (check EODHD_API_KEY / connectivity)")
        return
    click.echo(
        f"{series_id}: {len(df)} rows {df['date'].min().date()} -> {df['date'].max().date()}"
    )


@click.command("data-health")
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


@click.command("eodhd-health")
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


@click.command("data-contracts")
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


@click.command("warehouse-report")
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


@click.command("intraday-accumulate")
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


@click.group("openbb")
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


def register(cli: click.Group) -> None:
    """Add this package's commands to the root group (see ``quant.cli``)."""
    cli.add_command(ingest)
    cli.add_command(symbols)
    cli.add_command(show)
    cli.add_command(macro_cmd)
    cli.add_command(macro_ingest_cmd)
    cli.add_command(data_health_cmd)
    cli.add_command(eodhd_health_cmd)
    cli.add_command(data_contracts_cmd)
    cli.add_command(warehouse_report_cmd)
    cli.add_command(intraday_accumulate_cmd)
    cli.add_command(openbb_group)
