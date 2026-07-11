"""Daily pipeline: ingest → backtest signals → (optional) submit orders.

Run directly (`uv run python -m quant.scheduler.flows.daily`) or deploy via Prefect:
  prefect deployment run daily-signal
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from loguru import logger
from prefect import flow, task

from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.core.types import OrderSide
from quant.data.ingest import ingest
from quant.data.storage.duckdb_store import DuckDBStore
from quant.execution.risk import RiskManager
from quant.strategy.sma_crossover import SmaCrossover


@task
def fetch(symbols: list[str], lookback_days: int = 400) -> list[Symbol]:
    end = datetime.now(tz=UTC)
    start = end - timedelta(days=lookback_days)
    parsed = [Symbol.parse(s) for s in symbols]
    for sym in parsed:
        ingest(sym, start=start, end=end, timeframe="1d")
    return parsed


@task
def generate_signals(symbols: list[Symbol], fast: int = 20, slow: int = 50) -> dict[str, int]:
    store = DuckDBStore()
    strat = SmaCrossover(fast=fast, slow=slow)
    out: dict[str, int] = {}
    for sym in symbols:
        bars = store.read_bars(sym, "1d")
        if bars.empty:
            continue
        sig = strat.signals(bars)
        action = 0
        if bool(sig.long_entries.iloc[-1]):
            action = 1
        elif bool(sig.long_exits.iloc[-1]):
            action = -1
        out[str(sym)] = action
    store.close()
    return out


def flow_risk_manager() -> RiskManager:
    """The flow's pre-trade gateway: conservative kill-switch defaults.

    ``max_orders_per_window`` guards against runaway order loops, not batch
    size — it must stay above any legitimate full-universe rebalance (the
    committed baseline is ~90 names), or the tail of a large rebalance gets
    silently dropped."""
    return RiskManager(
        max_position_pct=0.20,
        price_band_pct=0.20,
        max_orders_per_window=500,
        max_symbol_position_pct=0.25,
    )


@task
def place_paper_orders(
    signals: dict[str, int], broker: PaperBroker, notional: float = 10_000
) -> None:
    rm = flow_risk_manager()
    store = DuckDBStore()
    for sym_str, action in signals.items():
        if action == 0:
            continue
        sym = Symbol.parse(sym_str)
        bars = store.read_bars(sym, "1d")
        mark = float(bars["close"].iloc[-1])
        broker.set_mark(sym, mark)
        side = OrderSide.BUY if action == 1 else OrderSide.SELL
        qty = notional / mark
        from quant.core.types import Order, OrderType

        order = Order(
            client_id=f"daily-{sym_str}", symbol=sym, side=side, type=OrderType.MARKET, qty=qty
        )
        check = rm.check(order, broker.account(), mark)
        if not check.ok:
            logger.warning("Risk block {}: {}", sym, check.reason)
            continue
        result = broker.submit(order)
        logger.info("Order {} → {} status={}", sym, side.value, result.status)
    store.close()


@flow(name="daily-signal")
def daily_flow(symbols: list[str], cash: float = 100_000.0) -> None:
    parsed = fetch(symbols)
    signals = generate_signals(parsed)
    logger.info("Signals: {}", signals)
    broker = PaperBroker(initial_cash=cash)
    place_paper_orders(signals, broker)
    acct = broker.account()
    logger.info("Final equity={} cash={} positions={}", acct.equity, acct.cash, len(acct.positions))


if __name__ == "__main__":
    daily_flow(["us.stock.AAPL", "us.stock.MSFT", "crypto.spot.BTC/USDT"])
