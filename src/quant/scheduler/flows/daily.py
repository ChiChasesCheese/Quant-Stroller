"""Daily pipeline: ingest → signals → paper orders + health/reconcile patrol.

Run directly (`uv run python -m quant.scheduler.flows.daily`) or deploy via Prefect:
  prefect deployment run daily-signal

Patrol tasks (qs-f99): ``data-health`` + cross-source reconcile always run; failures
and zero-output land on the unified notify outlet (console + JSONL FileSink, optional
webhook) so a dead routine is visible within the next daily cycle (~24h).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
from loguru import logger
from prefect import flow, task

from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.core.types import Order, OrderSide, OrderType
from quant.data.health import HealthReport, ReconcileReport, cross_source_reconcile, health_report
from quant.data.ingest import ingest
from quant.data.quality import Severity
from quant.data.storage.duckdb_store import DuckDBStore
from quant.execution.risk import RiskManager
from quant.experiment.decay_monitor import (
    DEFAULT_DECAY_ALERT_PATH,
    BookDecayInput,
    DecayMonitor,
    DecaySink,
    DefaultDecayMonitor,
    NullDecaySink,
    file_decay_sink,
)
from quant.notify import (
    ConsoleSink,
    FileSink,
    Level,
    Notification,
    NotificationManager,
    NotificationSink,
    WebhookSink,
)
from quant.strategy.sma_crossover import SmaCrossover

DEFAULT_ALERT_PATH = Path("research/ops/routine_alerts.jsonl")
PairFetcher = Callable[[str], tuple[pd.DataFrame, pd.DataFrame] | None]


@dataclass(frozen=True)
class RoutineResult:
    """One patrol/trading routine outcome for the unified alert outlet."""

    name: str
    ok: bool
    n_output: int
    detail: str
    data: dict[str, Any] = field(default_factory=dict)


def routine_notification(result: RoutineResult) -> Notification:
    if result.ok and result.n_output > 0:
        level = Level.INFO
    elif result.n_output == 0:
        level = Level.ERROR
    else:
        level = Level.ERROR
    title = f"{'OK' if result.ok else 'FAIL'} — {result.name}"
    if result.n_output == 0 and result.ok is False:
        title = f"ZERO — {result.name}"
    return Notification(
        kind="routine",
        title=title,
        body=result.detail,
        level=level,
        data={"name": result.name, "ok": result.ok, "n_output": result.n_output, **result.data},
    )


def evaluate_data_health(
    store: Any,
    *,
    symbols: list[str] | None = None,
    timeframe: str = "1d",
) -> RoutineResult:
    """Run :func:`health_report` and map to a :class:`RoutineResult`."""
    try:
        report: HealthReport = health_report(store, symbols=symbols, timeframe=timeframe)
    except Exception as exc:  # patrol must never kill the trading half
        return RoutineResult(
            name="data-health",
            ok=False,
            n_output=0,
            detail=f"{type(exc).__name__}: {exc}",
        )
    n = len(report.results)
    if n == 0:
        return RoutineResult(
            name="data-health",
            ok=False,
            n_output=0,
            detail="zero symbols audited (empty store or empty symbol filter)",
            data={"timeframe": timeframe},
        )
    return RoutineResult(
        name="data-health",
        ok=report.ok,
        n_output=n,
        detail=report.format().splitlines()[0],
        data={"timeframe": timeframe, "counts": report.counts, "worst": report.worst.value},
    )


def evaluate_cross_source_reconcile(
    symbols: list[str],
    *,
    fetch_pair: PairFetcher,
) -> RoutineResult:
    """Reconcile Yahoo vs EODHD (or injected pairs) per symbol via return gaps."""
    if not symbols:
        return RoutineResult(
            name="reconcile-eodhd-yahoo",
            ok=False,
            n_output=0,
            detail="zero symbols requested",
        )
    fails: list[str] = []
    n_ok = 0
    details: list[str] = []
    for sym in symbols:
        try:
            pair = fetch_pair(sym)
        except Exception as exc:
            fails.append(sym)
            details.append(f"{sym}: fetch {type(exc).__name__}: {exc}")
            continue
        if pair is None:
            fails.append(sym)
            details.append(f"{sym}: no pair (missing key/data)")
            continue
        left, right = pair
        if getattr(left, "empty", True) or getattr(right, "empty", True):
            fails.append(sym)
            details.append(f"{sym}: empty bars")
            continue
        rep: ReconcileReport = cross_source_reconcile(left, right)
        if rep.verdict is Severity.FAIL:
            fails.append(sym)
            details.append(f"{sym}: {rep.message}")
        else:
            n_ok += 1
            details.append(f"{sym}: {rep.verdict.value} corr={rep.correlation:.4f}")
    n_out = n_ok + len(fails)
    ok = not fails and n_ok > 0
    return RoutineResult(
        name="reconcile-eodhd-yahoo",
        ok=ok,
        n_output=n_out,
        detail="; ".join(details) if details else "no reconcile output",
        data={"n_ok": n_ok, "n_fail": len(fails), "fails": fails},
    )


def default_eodhd_yahoo_fetcher(
    lookback_days: int = 400,
) -> PairFetcher:
    """Build a network fetcher; returns ``None`` for a symbol when credentials/data missing.

    Vendors come from ``quant.data.ingest._SOURCE_BUILDERS`` (data-layer seam) —
    scheduler must not import ``quant.data.sources.*`` (layer discipline).
    """

    def _fetch(sym_str: str) -> tuple[pd.DataFrame, pd.DataFrame] | None:
        from quant.config import settings
        from quant.data.ingest import _SOURCE_BUILDERS

        key = (settings().eodhd_api_key or "").strip()
        if not key:
            return None
        end = datetime.now(tz=UTC)
        start = end - timedelta(days=lookback_days)
        sym = Symbol.parse(sym_str)
        yahoo_src = _SOURCE_BUILDERS["yahoo"]({"adjusted": True})
        eodhd_src = _SOURCE_BUILDERS["eodhd"]({"adjusted": True})
        yahoo = yahoo_src.fetch_bars(sym, start=start, end=end, timeframe="1d")
        eodhd = eodhd_src.fetch_bars(sym, start=start, end=end, timeframe="1d")
        return yahoo, eodhd

    return _fetch


def evaluate_promoted_decay(
    inputs: list[BookDecayInput],
    *,
    monitor: DecayMonitor | None = None,
    sink: DecaySink | None = None,
) -> RoutineResult:
    """Run :class:`DecayMonitor` over promoted books, emit each report to the decay sink.

    Each :class:`~quant.experiment.decay_monitor.DecayReport` lands in ``decay_alerts.jsonl``
    (via ``sink``); the returned :class:`RoutineResult` is a one-line summary that joins the
    unified ``routine_alerts`` stream (``ok=False`` when any book's verdict is ``fail`` — a
    decaying promoted book is visible within the next daily cycle, like a dead routine).
    Callers feed the return streams (no ``DataSource`` pull here); a ledger-backed default
    provider is a follow-up.
    """
    if not inputs:
        return RoutineResult(
            name="promoted-decay",
            ok=False,
            n_output=0,
            detail="zero promoted books to monitor",
        )
    mon = monitor or DefaultDecayMonitor()
    dsink = sink or NullDecaySink()
    verdicts = {"ok": 0, "warn": 0, "fail": 0}
    fails: list[str] = []
    for inp in inputs:
        rep = mon.evaluate(
            book_id=inp.book_id,
            paper_returns=inp.paper_returns,
            live_returns=inp.live_returns,
            decision_ts=inp.decision_ts,
        )
        dsink.emit(rep)
        verdicts[rep.verdict] += 1
        if rep.verdict == "fail":
            fails.append(f"{inp.book_id}: {rep.who_loses}")
    n = len(inputs)
    detail = (
        "; ".join(fails)
        if fails
        else f"{n} books ok/warn (ok={verdicts['ok']} warn={verdicts['warn']})"
    )
    return RoutineResult(
        name="promoted-decay",
        ok=not fails,
        n_output=n,
        detail=detail,
        data={"verdicts": verdicts, "fails": fails},
    )


def publish_routine_alerts(
    results: list[RoutineResult],
    *,
    alert_path: Path | str = DEFAULT_ALERT_PATH,
    webhook_url: str | None = None,
) -> int:
    """Fan results to console + durable JSONL (+ optional webhook). Always emits.

    Successes are INFO heartbeats; failures / zero-output are ERROR — greppable in
    ``research/ops/routine_alerts.jsonl`` within one daily cycle.
    """
    sinks: list[NotificationSink] = [ConsoleSink(min_level=Level.INFO), FileSink(Path(alert_path))]
    if webhook_url:
        sinks.append(WebhookSink(url=webhook_url))
    mgr = NotificationManager(sinks)
    sent = 0
    for result in results:
        sent += mgr.notify(routine_notification(result))
    return sent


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
        if side is OrderSide.SELL:
            # action == -1 comes from `long_exits` (generate_signals; SmaCrossover has no
            # short leg), so it means CLOSE a long, never open one. Cap the sell at the held
            # long quantity and skip when flat/short — a long-exit signal must not open or
            # extend a naked short on an empty book.
            held = next((p.qty for p in broker.positions() if str(p.symbol) == sym_str), 0.0)
            if held <= 0:
                logger.info("Exit signal for {} but no long position held; skip", sym)
                continue
            qty = min(qty, held)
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


@task
def run_data_health(
    symbols: list[str] | None = None,
    timeframe: str = "1d",
) -> RoutineResult:
    store = DuckDBStore()
    try:
        return evaluate_data_health(store, symbols=symbols, timeframe=timeframe)
    finally:
        store.close()


@task
def run_cross_source_reconcile(
    symbols: list[str],
    *,
    lookback_days: int = 400,
) -> RoutineResult:
    return evaluate_cross_source_reconcile(
        symbols, fetch_pair=default_eodhd_yahoo_fetcher(lookback_days=lookback_days)
    )


@task
def run_promoted_decay(
    inputs: list[BookDecayInput],
    *,
    alert_path: str | Path = DEFAULT_DECAY_ALERT_PATH,
) -> RoutineResult:
    return evaluate_promoted_decay(inputs, sink=file_decay_sink(alert_path))


@flow(name="daily-signal")
def daily_flow(
    symbols: list[str],
    cash: float = 100_000.0,
    *,
    alert_path: str | Path = DEFAULT_ALERT_PATH,
    webhook_url: str | None = None,
    run_patrol: bool = True,
    decay_inputs: list[BookDecayInput] | None = None,
    decay_alert_path: str | Path = DEFAULT_DECAY_ALERT_PATH,
) -> list[RoutineResult]:
    """Trading path + optional patrol; always publishes routine results when patrol on.

    When ``decay_inputs`` is supplied (promoted books + their paper/live streams), the
    ``promoted-decay`` patrol runs alongside ``data-health``: each book's DecayReport is
    appended to ``decay_alert_path`` and a summary joins the routine alert stream.
    """
    parsed = fetch(symbols)
    signals = generate_signals(parsed)
    logger.info("Signals: {}", signals)
    broker = PaperBroker(initial_cash=cash)
    place_paper_orders(signals, broker)
    acct = broker.account()
    logger.info("Final equity={} cash={} positions={}", acct.equity, acct.cash, len(acct.positions))

    signal_routine = RoutineResult(
        name="signals",
        ok=bool(signals),
        n_output=len(signals),
        detail=f"{len(signals)} symbols with actions" if signals else "zero signals produced",
        data={"actions": signals},
    )
    results: list[RoutineResult] = [signal_routine]
    if run_patrol:
        results.append(run_data_health(symbols))
        results.append(run_cross_source_reconcile(symbols))
        if decay_inputs:
            results.append(run_promoted_decay(decay_inputs, alert_path=decay_alert_path))
    publish_routine_alerts(results, alert_path=alert_path, webhook_url=webhook_url)
    return results


if __name__ == "__main__":
    daily_flow(["us.stock.AAPL", "us.stock.MSFT", "crypto.spot.BTC/USDT"])
