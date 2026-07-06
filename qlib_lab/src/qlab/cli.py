"""qlab CLI: dump bundles, run mining recipes, list vault factors."""

from __future__ import annotations

from pathlib import Path

import click

DEFAULT_QLIB_DIR = Path(__file__).resolve().parents[2] / ".qlib_data" / "default"


@click.group()
def main() -> None:
    """Isolated qlib alpha-mining lab (see docs/superpowers/specs/2026-07-04-*)."""


@main.command()
@click.option("--csv-dir", type=click.Path(exists=True, path_type=Path), required=True)
@click.option("--qlib-dir", type=click.Path(path_type=Path), default=DEFAULT_QLIB_DIR)
def dump(csv_dir: Path, qlib_dir: Path) -> None:
    """Build a qlib .bin bundle from staged per-symbol CSVs."""
    from qlab.data import dump as _dump

    out = _dump(csv_dir, qlib_dir)
    click.echo(f"bundle ready: {out}")


@main.command("stage-baseline")
@click.option("--staging", type=click.Path(path_type=Path), required=True)
@click.option("--symbols", default="", help="comma-separated codes; empty = all committed")
@click.option("--start", default="2004-01-01")
def stage_baseline(staging: Path, symbols: str, start: str) -> None:
    """Stage the committed market_data/ daily baseline into qlib staging CSVs."""
    import pandas as pd
    from quant.core.symbols import Symbol
    from quant.data.storage.csv_store import CsvBarStore

    from qlab.data import stage_bars

    store = CsvBarStore()
    codes = [s.strip() for s in symbols.split(",") if s.strip()] or sorted(
        p.parent.parent.name for p in (store.root / "us" / "stock").glob("*/1d/bars.csv")
    )
    frames = {}
    for code in codes:
        sym = Symbol.parse(f"us.stock.{code}")
        bars = store.read_bars(sym, "1d", pd.Timestamp(start, tz="UTC"), None)
        if not bars.empty:
            frames[code] = bars
    written = stage_bars(frames, staging)
    click.echo(f"staged {len(written)} symbols -> {staging}")


@main.command("stage-lake")
@click.option("--exchange", default="US", help="lake exchange dir (US/FOREX/CC/GBOND/INDX)")
@click.option("--codes", default=None, help="comma-separated codes; default = whole universe")
@click.option("--staging", type=click.Path(path_type=Path), required=True)
@click.option("--lake-root", type=click.Path(path_type=Path), default=None)
@click.option("--start", default="2004-01-01")
def stage_lake(
    exchange: str, codes: str | None, staging: Path, lake_root: Path | None, start: str
) -> None:
    """Stage instruments from the EODHD data lake.

    For ``US`` (no explicit --codes) this stages the **L2** universe:
    :func:`quant.data.panel.us_ohlcv_panels` = lake L1 (adjusted) + SP500 PIT mask +
    clean, so qlib mines the exact survivorship-free universe run_experiment gates.
    For other exchanges (or explicit --codes) it stages lake L1 bars directly (fixed
    baskets have no index-membership/survivorship concept). Root from --lake-root or
    $QUANT_LAKE_ROOT."""
    import pandas as pd

    from qlab.data import stage_bars, stage_ohlcv_panels

    since = pd.Timestamp(start, tz="UTC").to_pydatetime()
    if exchange == "US" and not codes:
        from datetime import UTC, datetime

        from quant.data.panel import us_ohlcv_panels

        panels = us_ohlcv_panels(since, datetime.now(tz=UTC), lake_root=lake_root)
        written = stage_ohlcv_panels(panels, staging)
        click.echo(f"staged {len(written)} US L2 symbols (SP500 PIT, cleaned) -> {staging}")
        return

    from quant.data.lake import lake_bars, lake_universe

    universe = (
        [c.strip() for c in codes.split(",")] if codes else lake_universe(exchange, root=lake_root)
    )
    frames = {}
    for code in universe:
        bars = lake_bars(exchange, code, root=lake_root, start=since)
        if not bars.empty:
            frames[code] = bars
    written = stage_bars(frames, staging)
    click.echo(f"staged {len(written)}/{len(universe)} lake L1 symbols ({exchange}) -> {staging}")


@main.command("stage-cn")
@click.option("--universe", default="hs300+zz500", help="'+'-joined index names (cn_ashare)")
@click.option("--staging", type=click.Path(path_type=Path), required=True)
@click.option("--start", default="2010-01-01")
def stage_cn(universe: str, staging: Path, start: str) -> None:
    """Stage the full-OHLCV A-share universe (fornax jqdata via cn_ohlcv_panels:
    survivorship-free, pre_close-adjusted, PIT-masked) — candle/volume expressions work."""
    import pandas as pd
    from quant.data.cn_ashare import cn_ohlcv_panels

    from qlab.data import stage_ohlcv_panels

    panels = cn_ohlcv_panels(universe, start=pd.Timestamp(start, tz="UTC").to_pydatetime())
    written = stage_ohlcv_panels(panels, staging)
    click.echo(f"staged {len(written)} symbols ({universe}) -> {staging}")


@main.command("stage-panel")
@click.option("--parquet", type=click.Path(exists=True, path_type=Path), required=True)
@click.option("--staging", type=click.Path(path_type=Path), required=True)
@click.option("--volume-parquet", type=click.Path(exists=True, path_type=Path), default=None)
def stage_panel(parquet: Path, staging: Path, volume_parquet: Path | None) -> None:
    """Stage a close panel parquet (dates x tickers — e.g. fornax research/data_cache)
    into qlib staging CSVs. Close-only bundles: use close/volume expressions only."""
    import pandas as pd

    from qlab.data import stage_close_panel

    close = pd.read_parquet(parquet)
    volume = pd.read_parquet(volume_parquet) if volume_parquet else None
    written = stage_close_panel(close, staging, volume=volume)
    click.echo(f"staged {len(written)} symbols -> {staging}")


@main.command()
@click.option(
    "--recipe", "recipe_path", type=click.Path(exists=True, path_type=Path), required=True
)
@click.option("--qlib-dir", type=click.Path(exists=True, path_type=Path), default=DEFAULT_QLIB_DIR)
@click.option("--vault-root", type=click.Path(path_type=Path), default=None)
@click.option("--overwrite", is_flag=True, default=False)
def mine(recipe_path: Path, qlib_dir: Path, vault_root: Path | None, overwrite: bool) -> None:
    """Run a mining recipe (expression or model mode) and persist survivors into quant.vault."""
    from qlab.mine import Recipe, run_mining, run_model_mining

    recipe = Recipe.from_yaml(recipe_path)
    if recipe.handler:
        results = [run_model_mining(recipe, qlib_dir, vault_root=vault_root, overwrite=overwrite)]
    else:
        results = run_mining(recipe, qlib_dir, vault_root=vault_root, overwrite=overwrite)
    for r in results:
        mark = "SAVED" if r.persisted else "skip "
        click.echo(
            f"{mark} {r.factor_id:40s} rank_ic={r.metrics.get('rank_ic', 0):+.4f} "
            f"rank_icir={r.metrics.get('rank_icir', 0):+.3f} n={int(r.metrics.get('n_days', 0))}"
        )
    click.echo(f"{sum(r.persisted for r in results)}/{len(results)} persisted")


@main.command()
@click.option(
    "--recipe", "recipe_path", type=click.Path(exists=True, path_type=Path), required=True
)
@click.option("--vault-root", type=click.Path(path_type=Path), default=None)
@click.option("--overwrite", is_flag=True, default=False)
@click.option("--skip-stage", is_flag=True, default=False, help="reuse existing staging CSVs")
@click.option("--skip-dump", is_flag=True, default=False, help="reuse the existing bundle")
@click.pass_context
def pipeline(
    ctx: click.Context,
    recipe_path: Path,
    vault_root: Path | None,
    overwrite: bool,
    skip_stage: bool,
    skip_dump: bool,
) -> None:
    """Stage -> dump -> mine in one command, driven by the recipe's `bundle:` block —
    the remote-automation entry point (one tmux line on fornax runs a whole campaign)."""
    from qlab.data import dump as _dump
    from qlab.mine import Recipe

    recipe = Recipe.from_yaml(recipe_path)
    b = recipe.bundle
    for key in ("source", "staging", "qlib_dir"):
        if key not in b:
            raise click.UsageError(f"recipe.bundle missing {key!r} (needed by pipeline)")
    staging, qlib_dir = Path(b["staging"]), Path(b["qlib_dir"])

    if not skip_stage:
        source = b["source"]
        if source == "baseline":
            ctx.invoke(
                stage_baseline,
                staging=staging,
                symbols=b.get("symbols", ""),
                start=b.get("start", "2004-01-01"),
            )
        elif source == "cn":
            ctx.invoke(
                stage_cn,
                universe=b.get("universe", "hs300+zz500"),
                staging=staging,
                start=b.get("start", "2010-01-01"),
            )
        elif source == "panel":
            ctx.invoke(
                stage_panel,
                parquet=Path(b["parquet"]),
                staging=staging,
                volume_parquet=Path(b["volume_parquet"]) if b.get("volume_parquet") else None,
            )
        else:
            raise click.UsageError(f"unknown bundle.source {source!r} (baseline|cn|panel)")

    if not skip_dump:
        _dump(staging, qlib_dir)
        click.echo(f"bundle ready: {qlib_dir}")

    ctx.invoke(
        mine, recipe_path=recipe_path, qlib_dir=qlib_dir, vault_root=vault_root, overwrite=overwrite
    )


@main.command("list")
@click.option("--vault-root", type=click.Path(path_type=Path), default=None)
def list_(vault_root: Path | None) -> None:
    """List factors currently in the vault."""
    from quant import vault

    df = vault.list_factors(root=vault_root)
    if df.empty:
        click.echo("vault empty")
        return
    click.echo(df[["factor_id", "source", "universe", "created_at"]].to_string(index=False))
