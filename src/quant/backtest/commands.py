"""``quant.backtest``'s CLI surface (qs-e1nu.11). Registered by ``quant.cli``."""

from __future__ import annotations

import sys

import click

from quant.core.symbols import Symbol


@click.command()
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


def register(cli: click.Group) -> None:
    """Add this package's commands to the root group (see ``quant.cli``)."""
    cli.add_command(backtest)
