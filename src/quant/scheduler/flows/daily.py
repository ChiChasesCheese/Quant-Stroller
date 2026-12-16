"""Daily pipeline: BookSpec weights → LiveEngine.tick + health/reconcile/decay patrol.

Production path (qs-1yp.14): ``BookSpec`` / target weights reconcile through
``LiveEngine.tick`` (wired through ``ProtectionManager``, qs-1yp.16) — the same execution
seam ``papertrack.run_track`` uses. The legacy NON-PROD SMA-crossover demo path was retired
in qs-6yyk.5 (zero production callers; ``papertrack.track`` and ``daily_flow(book=)`` are the
only production entries).

Deploy via Prefect:
  prefect deployment run daily-signal

Patrol tasks: ``data-health`` + cross-source reconcile + ``promoted-decay`` (DecayMonitor)
+ ``cost-drift`` always run when patrol is on; failures / zero-output / threshold breaches
land on the unified notify outlet (console + JSONL FileSink, optional webhook) so a dead
routine or decaying promoted book is visible within the next daily cycle (~24h). Desk health
bar reads ``decay_alerts.jsonl`` + ``routine_alerts.jsonl``. Does not write reconcile→ledger
(that remains ``qs-av1``).

The book path also appends every realized fill (three TCA prices) to
:mod:`quant.execution.fill_log`, which is what makes ``cost-drift`` schedulable: a Prefect run
is a fresh process, so the patrol needs a rolling window on disk rather than the single tick
it just ran (qs-ddil, closing qs-2cm8/#480's missing data source).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
from loguru import logger
from prefect import flow, task

from quant.broker.base import BaseBroker
from quant.broker.paper import PaperBroker
from quant.broker.paper_options import PaperOptionsBroker
from quant.core.cost_model import COST_PROFILE_ARTIFACT
from quant.core.symbols import Symbol
from quant.core.types import Position
from quant.data.health import HealthReport, ReconcileReport, cross_source_reconcile, health_report
from quant.data.ingest import ingest
from quant.data.quality import Severity
from quant.data.storage.duckdb_store import DuckDBStore
from quant.execution.boot_reconcile import (
    BootClearance,
    BootClearanceError,
    BootReconcileHaltError,
    require_aligned_boot,
    require_reconciled,
)
from quant.execution.broker_factory import (
    LiveBrokerConfigError,
    VenueMode,
    resolve_brokers,
    venue_mode,
)
from quant.execution.cost_drift import CostDriftReport, run_cost_drift_patrol
from quant.execution.engine import LiveEngine, TickResult
from quant.execution.fill_log import (
    append_fills,
    broker_source,
    default_fill_log_path,
    load_fills,
    measurable_fills,
)
from quant.execution.protections import (
    ProtectionContext,
    ProtectionManager,
    default_live_protections,
    protected_tick,
)
from quant.execution.risk import RiskManager, pretrade_gateway
from quant.execution.router import BrokerRouter
from quant.execution.trade_db import TradeDB
from quant.experiment.decay_monitor import (
    DEFAULT_DECAY_ALERT_PATH,
    BookDecayInput,
    DecaySink,
    DefaultDecayMonitor,
    NullDecaySink,
    alert_decay_sink,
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
from quant.papertrack.spec import BookSpec
from quant.risk.calibration_patrol import (
    DEFAULT_CALIBRATION_ALERT_PATH,
    BookCalibrationInput,
    CalibrationMonitor,
    CalibrationSink,
    DefaultCalibrationMonitor,
    NullCalibrationSink,
    file_calibration_sink,
)

DEFAULT_ALERT_PATH = Path("research/ops/routine_alerts.jsonl")
DEFAULT_COST_DRIFT_ALERT_PATH = Path("research/ops/cost_drift_alerts.jsonl")
#: How far back the cost-drift patrol pools fills. A tier is a claim about the CURRENT market:
#: too short and every day's handful of fills is noise, too long and a resolved drift alarm
#: never clears. One trading quarter is the compromise (qs-ddil).
DEFAULT_COST_DRIFT_LOOKBACK_DAYS = 63
PairFetcher = Callable[[str], tuple[pd.DataFrame, pd.DataFrame] | None]

# Injectable webhook transport for hermetic tests (daily decay breach → notify).
_webhook_transport: Callable[[str, dict[str, Any]], None] | None = None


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


def default_reconcile_fetcher(
    lookback_days: int = 400,
) -> PairFetcher:
    """Build a network fetcher: Yahoo vs each symbol's current default :class:`DataSource`.

    Was Yahoo-vs-EODHD; the EODHD key has returned 401 on every route since 2026-07-31, so
    the second leg is now ``quant.data.ingest.default_source_for`` (the market's registered
    default — ``raw`` for us/fx/crypto, ``jqdata`` for cn) instead of a dead vendor. ``raw``
    raises :class:`~quant.data.sources.raw_src.RawUnavailableError` off fornax; the caller
    (:func:`evaluate_cross_source_reconcile`) already catches per-symbol fetch exceptions, so
    this degrades to a per-symbol FAIL off-host rather than crashing the patrol.

    Vendors come from ``quant.data.ingest`` (data-layer seam) — scheduler must not import
    ``quant.data.sources.*`` (layer discipline).
    """

    def _fetch(sym_str: str) -> tuple[pd.DataFrame, pd.DataFrame] | None:
        from quant.data.ingest import _SOURCE_BUILDERS, default_source_for

        end = datetime.now(tz=UTC)
        start = end - timedelta(days=lookback_days)
        sym = Symbol.parse(sym_str)
        yahoo_src = _SOURCE_BUILDERS["yahoo"]({"adjusted": True})
        default_src = default_source_for(sym)
        yahoo = yahoo_src.fetch_bars(sym, start=start, end=end, timeframe="1d")
        default_bars = default_src.fetch_bars(sym, start=start, end=end, timeframe="1d")
        return yahoo, default_bars

    return _fetch


def evaluate_promoted_decay(
    inputs: list[BookDecayInput],
    *,
    monitor: DefaultDecayMonitor | None = None,
    sink: DecaySink | None = None,
) -> RoutineResult:
    """Run :class:`DefaultDecayMonitor` over promoted books, emit each report to the decay sink.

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


def evaluate_cost_drift_routine(
    *,
    fill_log_path: str | Path | None = None,
    committed_path: str | Path = COST_PROFILE_ARTIFACT,
    lookback_days: int = DEFAULT_COST_DRIFT_LOOKBACK_DAYS,
    notify: NotificationManager | None = None,
    now: datetime | None = None,
) -> RoutineResult:
    """Re-estimate realized cost from the recent fill log and diff it against the committed tier.

    The data source qs-2cm8/#480 deliberately did not build: ``fills`` come from
    :mod:`quant.execution.fill_log`, which the book path now appends to on every tick, so a
    fresh Prefect process sees a rolling window instead of the single tick it just ran.

    ``lookback_days`` bounds that window because a cost tier is a claim about *today's*
    market — without it a drift alarm from last quarter never clears, and a genuine regime
    change takes months to become visible under the weight of stale fills.

    **Synthetic fills are excluded, not silently averaged in.** A PaperBroker fill's cost is
    the book's own ``slippage_bps`` plus a structural zero delay (see
    :mod:`quant.execution.fill_log`), so including it would diff the committed tier against a
    config value and would fire the day someone tunes that config. When the window holds only
    such fills the routine reports ``ok=False`` / ``n_output=0`` and says so — the same shape
    ``evaluate_promoted_decay`` uses for "zero books to monitor", and the same reason: a desk
    must be able to tell "no drift" from "nothing measurable was looked at".

    Report-only end to end: :func:`~quant.execution.cost_drift.run_cost_drift_patrol` never
    writes ``cost_profiles.csv``, and putting it on a cron does not change that.
    """
    since = (now or datetime.now(UTC)) - timedelta(days=lookback_days)
    records = load_fills(fill_log_path or default_fill_log_path(), since=since)
    fills = measurable_fills(records)
    n_synthetic = len(records) - len(fills)
    if not fills:
        detail = (
            f"{n_synthetic} paper/simulated fills in the last {lookback_days}d and no venue "
            "fills — measured cost there is the configured slippage_bps, not a measurement"
            if n_synthetic
            else f"zero fills in the last {lookback_days}d"
        )
        return RoutineResult(
            name="cost-drift",
            ok=False,
            n_output=0,
            detail=detail,
            data={"n_measurable": 0, "n_synthetic": n_synthetic, "drifted": []},
        )

    reports: list[CostDriftReport] = run_cost_drift_patrol(
        fills, committed_path=committed_path, notify=notify
    )
    drifted = [f"{r.market}/{r.scenario}" for r in reports if r.drifted]
    detail = (
        f"drift: {', '.join(drifted)} (report-only — cost_profiles.csv unchanged)"
        if drifted
        else f"{len(reports)} market/scenario tiers within band ({len(fills)} venue fills)"
    )
    return RoutineResult(
        name="cost-drift",
        ok=not drifted,
        n_output=len(reports),
        detail=detail,
        data={
            "n_measurable": len(fills),
            "n_synthetic": n_synthetic,
            "drifted": drifted,
            "report_only": True,
        },
    )


def evaluate_risk_calibration(
    inputs: list[BookCalibrationInput],
    *,
    monitor: CalibrationMonitor | None = None,
    sink: CalibrationSink | None = None,
) -> RoutineResult:
    """Run :class:`CalibrationMonitor` over books; emit each report to the calib sink.

    Each :class:`~quant.risk.calibration_patrol.CalibrationReport` lands in
    ``calibration_alerts.jsonl`` (via ``sink``); the returned :class:`RoutineResult`
    joins the unified ``routine_alerts`` stream (``ok=False`` when any book's
    verdict is ``fail`` — predicted↔realized drift is visible within one daily cycle).
    """
    if not inputs:
        return RoutineResult(
            name="risk-calibration",
            ok=False,
            n_output=0,
            detail="zero books to calibrate",
        )
    mon = monitor or DefaultCalibrationMonitor()
    csink = sink or NullCalibrationSink()
    verdicts = {"ok": 0, "warn": 0, "fail": 0}
    fails: list[str] = []
    for inp in inputs:
        rep = mon.evaluate(
            book_id=inp.book_id,
            returns=inp.returns,
            exposures=inp.exposures,
            weights=inp.weights,
            window=inp.window,
            min_train=inp.min_train,
            method=inp.method,
            band=inp.band,
            fail_frac=inp.fail_frac,
            family=inp.family,
        )
        csink.emit(rep)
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
        name="risk-calibration",
        ok=not fails,
        n_output=n,
        detail=detail,
        data={"verdicts": verdicts, "fails": fails},
    )


#: Routines that are the flow's TRADING half (everything else is patrol). A patrol
#: failure means "we could not check something"; one of these failing means the desk
#: did not trade today, which is a different conversation.
TRADING_ROUTINES: frozenset[str] = frozenset({"book-rebalance", "signals"})
FLOW_SUMMARY_ROUTINE = "flow-summary"


class TradingHaltedError(RuntimeError):
    """``daily_flow(raise_on_trading_failure=True)`` and the trading half failed."""


def summarize_trading_failures(results: list[RoutineResult]) -> list[RoutineResult]:
    """One flow-level routine when the trading half failed — else nothing (qs-e1nu.8).

    A boot-reconcile HALT (or a rejected ``venue_mode``) lands on ``book-rebalance`` with
    ``ok=False``, and stopped there: the Prefect run still ends Completed, because the
    flow deliberately returns its results instead of raising. So the day a book sends
    nothing, an operator watching *flow state* sees green and has to already know to grep
    the alert JSONL — the alert exists, but "you must know to look" is what an alert is
    supposed to replace.

    Returns a LIST so the happy path appends nothing at all: on a normal day the returned
    results and the published alert stream are byte-identical to the pre-qs-e1nu.8 flow,
    and a new ``ERROR``-level line appears only on a day that actually went wrong.

    Prefect state semantics are deliberately NOT changed by default. Two reasons, both
    concrete: (1) ``daily_flow`` returning ``list[RoutineResult]`` is the contract every
    caller and test in this repo depends on, and raising by default would convert a
    reported, alerted, fail-closed HALT into an exception those callers must now handle;
    (2) the failure is already fail-closed — no orders were sent — so a red flow state is
    an *alerting* preference, not a safety property. A desk that wants the red light sets
    ``raise_on_trading_failure=True`` on its deployment and gets a Failed run AFTER the
    alerts are published.
    """
    failed = [r for r in results if r.name in TRADING_ROUTINES and not r.ok]
    if not failed:
        return []
    names = ", ".join(f"{r.name}({r.detail})" for r in failed)
    logger.error("daily_flow: TRADING HALTED — {} routine(s) failed: {}", len(failed), names)
    return [
        RoutineResult(
            name=FLOW_SUMMARY_ROUTINE,
            ok=False,
            n_output=len(failed),
            detail=f"trading halted — {len(failed)} routine(s) sent no orders: {names}",
            data={"halted": [r.name for r in failed]},
        )
    ]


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
        if _webhook_transport is not None:
            sinks.append(WebhookSink(url=webhook_url, transport=_webhook_transport))
        else:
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


# ---------------------------------------------------------------------------
# Production path: BookSpec → LiveEngine.tick (same seam as papertrack)
# ---------------------------------------------------------------------------


def book_engine(
    spec: BookSpec,
    *,
    cash: float | None = None,
    mode: VenueMode | None = None,
    clearance: BootClearance | None = None,
    client_id_scope: str | None = None,
) -> tuple[LiveEngine, PaperBroker, BrokerRouter]:
    """Wire LiveEngine like ``papertrack.track._replay`` — identical knobs.

    Broker construction goes through ``broker_factory.resolve_brokers`` so the
    dry-run↔live switch lives in one place (ADR-0008 / qs-lve.2). This function
    is the injected-marks paper *simulation* driver, so it requires
    ``venue_mode='paper'`` (the default): a real venue needs the live
    market-data feed path (``qs-lve.10``), not yet wired.

    ``clearance`` (qs-e1nu.1): the engine's required boot clearance. ``None``
    (default) is NOT a silent bypass — it means "this call has no persisted local
    state to reconcile against", and the fresh ``PaperBroker`` this function just
    built (the ``LiveBrokerConfigError`` below makes it provably paper) has no
    external venue that could have drifted, so the named
    ``BootClearance.for_simulated_venue`` exemption is minted here. The persisted
    book path (``_run_book_path`` with a ``trade_db_path``) passes a REAL clearance
    minted by ``require_aligned_boot``.
    """
    brokers = resolve_brokers(
        spec.market,
        mode=mode,
        initial_cash=spec.initial_cash if cash is None else cash,
        slippage_bps=spec.slippage_bps,
    )
    broker = brokers[0]
    if not isinstance(broker, PaperBroker):
        raise LiveBrokerConfigError(
            f"book_engine drives the injected-marks paper simulation; "
            f"venue_mode={mode or venue_mode()!r} needs the live market-data feed "
            f"path (qs-lve.10), not yet wired"
        )
    router = BrokerRouter(brokers)
    risk = pretrade_gateway(
        max_position_pct=spec.max_position_pct,
        max_gross_exposure=spec.max_gross_exposure,
        universe_size=len(spec.universe),
    )
    engine = LiveEngine(
        router,
        risk,
        min_trade_notional=spec.min_trade_notional,
        clearance=clearance
        or BootClearance.for_simulated_venue(
            "book_engine: freshly built in-process PaperBroker, no persisted local state"
        ),
        client_id_scope=client_id_scope,
    )
    return engine, broker, router


def book_client_id_scope(
    spec: BookSpec, now: datetime | None, mark_field: str | None = None
) -> str | None:
    """The order-id scope of one book rebalance: book, moment and decision time (qs-rnyt).

    A caller that pins ``now`` to the decision's as-of time gets order ids that a re-run of
    the same decision re-derives exactly, so the venue can recognise an order already sent.
    ``mark_field`` names the moment: a book that trades at the open AND the close of one bar
    (``overnight_etf``) makes two decisions at one ``now``, and they must not share ids. The
    time is normalised to UTC (naive values are taken as UTC), so one instant written in two
    timezones is one scope. ``now=None`` (wall clock) has no reproducible decision time, so
    the engine draws a random scope: ids stay unique, and a re-run cannot be recognised.
    """
    if now is None:
        return None
    ts = pd.Timestamp(now)
    ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
    return f"{spec.name}:{mark_field or '-'}:{ts.isoformat()}"


def resolve_book_targets(
    spec: BookSpec,
    panel: Mapping[str, pd.DataFrame],
    asof: pd.Timestamp,
    field: str = "close",
) -> dict[Symbol, float] | None:
    """Evaluate ``spec.target_weights`` → Symbol-keyed dict (``None`` = warm-up)."""
    raw = spec.target_weights(panel, asof, field)
    if raw is None:
        return None
    return {Symbol.parse(f"{spec.market}.{code}"): float(w) for code, w in raw.items()}


def _normalize_weights(
    spec: BookSpec, target_weights: Mapping[str, float] | Mapping[Symbol, float]
) -> dict[Symbol, float]:
    out: dict[Symbol, float] = {}
    for key, w in target_weights.items():
        if isinstance(key, Symbol):
            out[key] = float(w)
            continue
        s = str(key)
        if s.startswith(f"{spec.market}."):
            out[Symbol.parse(s)] = float(w)
        else:
            out[Symbol.parse(f"{spec.market}.{s}")] = float(w)
    return out


def _normalize_marks(
    marks: Mapping[str, float] | Mapping[Symbol, float],
) -> dict[Symbol, float]:
    out: dict[Symbol, float] = {}
    for key, px in marks.items():
        if isinstance(key, Symbol):
            out[key] = float(px)
        else:
            out[Symbol.parse(str(key))] = float(px)
    return out


def _venue_clearance(
    broker: BaseBroker,
    router: BrokerRouter,
    clearance: BootClearance | None,
    *,
    caller: str,
) -> BootClearance:
    """The clearance an engine over ``broker`` may run on (qs-e1nu.8).

    Paper venue → the caller's clearance if it has one, else the named
    ``for_simulated_venue`` exemption: an object constructed in this process has no
    "since our last run" to have drifted across.

    Anything else → a clearance that :func:`~quant.execution.boot_reconcile.
    require_reconciled` accepts for THESE brokers, right now. This is the reader the
    per-mint token was built for: ``clearance.reconciled`` alone would accept a genuine
    reconcile of a *different* venue, or one from last week.
    """
    if isinstance(broker, PaperBroker | PaperOptionsBroker):
        return clearance or BootClearance.for_simulated_venue(
            f"{caller}: in-process simulated venue ({type(broker).__name__}), no persisted "
            f"local state to reconcile against"
        )
    if clearance is None:
        raise BootClearanceError(
            f"{caller}: broker {type(broker).__name__} is a real venue — it needs a "
            f"BootClearance from require_aligned_boot(), not the simulated-venue exemption"
        )
    require_reconciled(clearance, router)
    return clearance


def rebalance_book(
    spec: BookSpec,
    *,
    marks: Mapping[str, float] | Mapping[Symbol, float],
    target_weights: Mapping[str, float] | Mapping[Symbol, float],
    now: datetime | None = None,
    cash: float | None = None,
    broker: BaseBroker | None = None,
    manager: ProtectionManager | None = None,
    equity_curve: pd.Series | None = None,
    clearance: BootClearance | None = None,
    mark_field: str | None = None,
) -> tuple[TickResult, BaseBroker]:
    """One production reconcile tick via ``protected_tick`` (``LiveEngine.tick`` + locks).

    Engine wiring matches papertrack so hermetic same-weights compares are exact.

    ``manager=None`` (default) skips locks; ``_run_book_path`` injects
    :func:`flow_protection_manager` for the production entrypoint (qs-jl1).

    ``clearance`` (qs-e1nu.1) is the engine's boot clearance, threaded down from
    ``_run_book_path``, which mints a REAL one via ``require_aligned_boot`` whenever
    the book has a persisted ``TradeDB`` to reconcile against. ``None`` falls back to
    the named ``BootClearance.for_simulated_venue`` exemption, valid ONLY when ``broker``
    is checked to BE a ``PaperBroker`` at runtime (not merely annotated as one) — an
    in-process venue with no state that could have drifted between runs.

    A **non-paper** broker is accepted (qs-e1nu.8 — the production book path can now
    resolve one from ``venue_mode``) but only with a clearance that
    :func:`~quant.execution.boot_reconcile.require_reconciled` accepts for THIS broker,
    right now. The old hard ``TypeError`` on any non-``PaperBroker`` is what pinned the
    whole path to paper; replacing it with "prove you reconciled" keeps the safety
    property while letting the switch through.

    Honest limit: without a persisted
    ``equity_curve`` the fallback is a single-point series from current account
    equity, so ``MaxDrawdownStop`` has no history and cannot trigger on a single
    call — real multi-day history needs qs-1kr's persistence.
    """
    scope = book_client_id_scope(spec, now, mark_field)
    if broker is None:
        engine, broker, _router = book_engine(
            spec, cash=cash, clearance=clearance, client_id_scope=scope
        )
    else:
        router = BrokerRouter([broker])
        risk = pretrade_gateway(
            max_position_pct=spec.max_position_pct,
            max_gross_exposure=spec.max_gross_exposure,
            universe_size=len(spec.universe),
        )
        engine = LiveEngine(
            router,
            risk,
            min_trade_notional=spec.min_trade_notional,
            clearance=_venue_clearance(broker, router, clearance, caller="rebalance_book"),
            client_id_scope=scope,
        )

    normalized_marks = _normalize_marks(marks)
    normalized_weights = _normalize_weights(spec, target_weights)
    ctx: ProtectionContext | None = None
    candidates: list[str] | None = None
    if manager is not None:
        tick_now = now or datetime.now(tz=UTC)
        eq = equity_curve
        if eq is None:
            eq = pd.Series([broker.account().equity], index=[pd.Timestamp(tick_now)], name="equity")
        ctx = ProtectionContext(now=tick_now, equity=eq)
        candidates = sorted(
            {*(str(s) for s in normalized_marks), *(str(s) for s in normalized_weights)}
        )

    result = protected_tick(
        engine,
        manager,
        marks=normalized_marks,
        target_weights=normalized_weights,
        ctx=ctx,
        candidates=candidates,
        now=now,
        scenario=spec.cost_scenario,
        fee_bps=spec.expected_fee_bps,
    )
    return result, broker


def load_marks_from_store(spec: BookSpec, store: Any, field: str = "close") -> dict[Symbol, float]:
    """Last bar ``field`` per universe member (skip empty / non-positive)."""
    marks: dict[Symbol, float] = {}
    for code in spec.universe:
        sym = Symbol.parse(f"{spec.market}.{code}")
        bars = store.read_bars(sym, "1d")
        if bars.empty or field not in bars.columns:
            continue
        px = float(bars[field].iloc[-1])
        if px > 0:
            marks[sym] = px
    return marks


def load_close_panel(spec: BookSpec, store: Any) -> dict[str, pd.DataFrame]:
    """Build a minimal ``{mark_field: date x code}`` panel from stored bars for weight callbacks."""
    frames: dict[str, pd.DataFrame] = {}
    for code in spec.universe:
        df = store.read_bars(Symbol.parse(f"{spec.market}.{code}"), "1d")
        if df.empty:
            continue
        frames[code] = df.set_index("ts").sort_index()
    panels: dict[str, pd.DataFrame] = {}
    for mark in spec.mark_fields:
        if not frames:
            panels[mark] = pd.DataFrame()
            continue
        panels[mark] = pd.DataFrame(
            {code: df[mark] for code, df in frames.items() if mark in df.columns}
        ).sort_index()
    return panels


@task
def place_book_orders(
    spec: Any,
    marks: dict[str, float],
    target_weights: dict[str, float],
    broker: Any,
    now: Any = None,
    *,
    manager: Any = None,
    equity_curve: Any = None,
    clearance: Any = None,
    mark_field: str | None = None,
) -> TickResult:
    """Prefect task wrapper around :func:`rebalance_book` (mutates ``broker``).

    ``spec``/``broker``/``now``/``manager``/``equity_curve``/``clearance`` are ``Any``
    so Prefect JSON schema skips BookSpec's ``WeightFn`` callable,
    ``ProtectionManager``'s stateful lock list and the sealed ``BootClearance``
    (same reason as ``daily_flow``'s ``book`` param).

    The ``broker`` check is ``BaseBroker``, not ``PaperBroker`` (qs-e1nu.8): the flat
    reject on every non-paper venue is the single line that made ADR-0008's venue switch
    unreachable from production. What replaces it is not laxer — a non-paper broker must
    arrive with a clearance ``require_reconciled`` accepts (see :func:`_venue_clearance`,
    called through ``rebalance_book``), which is a stronger claim than "is a PaperBroker".
    """
    if not isinstance(spec, BookSpec):
        raise TypeError(f"spec must be BookSpec, got {type(spec).__name__}")
    if not isinstance(broker, BaseBroker):
        raise TypeError(f"broker must be BaseBroker, got {type(broker).__name__}")
    if clearance is not None and not isinstance(clearance, BootClearance):
        raise TypeError(f"clearance must be BootClearance, got {type(clearance).__name__}")
    result, _ = rebalance_book(
        spec,
        marks=marks,
        target_weights=target_weights,
        now=now,
        broker=broker,
        manager=manager,
        equity_curve=equity_curve,
        clearance=clearance,
        mark_field=mark_field,
    )
    for order in result.submitted:
        logger.info(
            "Book tick {} → {} qty={}",
            order.symbol,
            order.side.value,
            order.qty,
        )
    for order, reason in result.blocked:
        logger.warning("Risk block {}: {}", order.symbol, reason)
    return result


def flow_risk_manager() -> RiskManager:
    """Reference pre-trade gateway config, kept as the qs-t435 regression-guard baseline.

    No longer wired to any trading path in this module (its only caller, the NON-PROD SMA
    demo, was retired in qs-6yyk.5) — kept as a live import for
    ``tests/risk/test_risk_gateway.py`` and ``tests/probes/test_qs_t435.py``, which pin the
    invariant that the production book gateway (``book_engine``'s ``RiskManager``) must not
    be WEAKER than this reference on the controls it sets (price band / order-rate cap /
    per-symbol position cap). Deleting this function would silently drop that regression
    guard rather than fix the gap it watches for.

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


def flow_protection_manager() -> ProtectionManager:
    """Production ProtectionManager for the daily schedule (qs-1yp.16).

    Distinct from research gates; Trade DB / heartbeat persistence stays qs-1yp.3.
    """
    return default_live_protections()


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
        symbols, fetch_pair=default_reconcile_fetcher(lookback_days=lookback_days)
    )


@task
def run_promoted_decay(
    inputs: list[BookDecayInput],
    *,
    alert_path: str | Path = DEFAULT_DECAY_ALERT_PATH,
    webhook_url: str | None = None,
) -> RoutineResult:
    """DecayMonitor patrol → JSONL (desk health) + threshold breaches → notify."""
    sink = alert_decay_sink(
        alert_path,
        webhook_url=webhook_url,
        console=True,
        webhook_transport=_webhook_transport,
    )
    return evaluate_promoted_decay(inputs, sink=sink)


@task
def run_cost_drift(
    *,
    fill_log_path: str | Path | None = None,
    committed_path: str | Path = COST_PROFILE_ARTIFACT,
    alert_path: str | Path = DEFAULT_COST_DRIFT_ALERT_PATH,
    lookback_days: int = DEFAULT_COST_DRIFT_LOOKBACK_DAYS,
) -> RoutineResult:
    """TCA→cost_profile drift patrol → JSONL audit trail + WARN to console on drift.

    Same three-layer shape as ``run_promoted_decay``: a pure evaluator, this thin Prefect
    ``@task``, and the ``daily_flow`` patrol block. ``ConsoleSink(min_level=WARN)`` keeps the
    in-band days quiet in CI while every report — drifted or not — lands in the file, so the
    audit trail shows the patrol ran rather than only that it complained."""
    Path(alert_path).parent.mkdir(parents=True, exist_ok=True)
    notify = NotificationManager([FileSink(Path(alert_path)), ConsoleSink(min_level=Level.WARN)])
    return evaluate_cost_drift_routine(
        fill_log_path=fill_log_path,
        committed_path=committed_path,
        lookback_days=lookback_days,
        notify=notify,
    )


@task
def run_risk_calibration(
    inputs: list[BookCalibrationInput],
    *,
    alert_path: str | Path = DEFAULT_CALIBRATION_ALERT_PATH,
) -> RoutineResult:
    return evaluate_risk_calibration(inputs, sink=file_calibration_sink(alert_path))


def _book_venue(
    book: BookSpec,
    *,
    cash: float,
    snapshot: tuple[float, list[Position]] | None,
    db: TradeDB | None,
    mode: VenueMode | None = None,
) -> tuple[BaseBroker, BootClearance]:
    """The production book path's venue + its boot clearance (qs-e1nu.8).

    ADR-0008's one switch is *which broker the router routes to*, so this asks
    :func:`~quant.execution.broker_factory.resolve_brokers` rather than naming a class:
    before this, ``_run_book_path`` said ``PaperBroker(...)`` outright and ``venue_mode``
    was unreachable from the only production book routine there is.

    The two modes differ in what counts as truth, and therefore in what may be exempted:

    ``paper`` — the venue is an in-memory object that dies with the process, so qs-1kr's
    persisted ``(cash, positions)`` snapshot IS its state and is seeded into it. Nothing
    external could have drifted, so the named ``for_simulated_venue`` exemption applies,
    exactly as before this ticket. **Bit-identical to the pre-qs-e1nu.8 path** — same
    constructor, same arguments, same order (pinned by
    ``tests/scheduler/test_daily_venue_mode.py``).

    ``sandbox``/``live`` — the venue's own positions are the truth, so the snapshot is
    NOT seeded (``resolve_brokers`` hard-rejects that) and there is no exemption: a real
    :class:`~quant.execution.boot_reconcile.BootClearance` from ``require_aligned_boot``
    is mandatory. That needs local state to diff against, so a ``trade_db_path`` is
    required too — without one there is nothing to reconcile, and "reconciled against
    nothing" is the same claim as "never reconciled".
    """
    m: VenueMode = mode or venue_mode()
    snap_cash, snap_positions = snapshot if snapshot is not None else (None, None)
    if m == "paper":
        broker = resolve_brokers(
            book.market,
            mode=m,
            initial_cash=cash if snap_cash is None else snap_cash,
            slippage_bps=book.slippage_bps,
            positions=snap_positions,
        )[0]
        if db is None:
            return broker, BootClearance.for_simulated_venue(
                "_run_book_path: venue_mode='paper' and no trade_db_path — fresh in-process "
                "simulated venue, nothing persisted across calls to reconcile"
            )
        # qs-e1nu.1: the boot gate on the ONE path with persisted local state to reconcile.
        # Honest limit unchanged in paper mode: the broker was rehydrated FROM `db`'s own
        # snapshot, so the POSITION leg is aligned by construction. The ORDER leg is a real
        # check (local in-flight orders the venue does not show), and the wiring is the
        # point — with a real venue selected above, both legs become real.
        # `book=` (qs-e1nu.8): two books pointed at one trade_db_path must not read each
        # other's in-flight orders as this book's drift.
        return broker, require_aligned_boot(BrokerRouter([broker]), db, book=book.name)

    if db is None:
        raise LiveBrokerConfigError(
            f"venue_mode={m!r} needs a trade_db_path: a real venue's first order must be "
            f"preceded by a boot reconcile against persisted local state (qs-e1nu.1), and "
            f"there is nothing to reconcile without one"
        )
    broker = resolve_brokers(
        book.market,
        mode=m,
        initial_cash=cash if snap_cash is None else snap_cash,
        slippage_bps=book.slippage_bps,
    )[0]
    return broker, require_aligned_boot(BrokerRouter([broker]), db, book=book.name)


def _run_book_path(
    book: BookSpec,
    *,
    cash: float,
    marks: Mapping[str, float] | None,
    target_weights: Mapping[str, float] | None,
    panel: Mapping[str, pd.DataFrame] | None,
    asof: pd.Timestamp | None,
    mark_field: str,
    now: datetime | None,
    fetch_lookback_days: int,
    trade_db_path: str | Path | None = None,
    fill_log_path: str | Path | None = None,
) -> RoutineResult:
    """Resolve marks/weights and tick LiveEngine; return a book-rebalance routine.

    ``trade_db_path=None`` (default) keeps the pre-qs-1kr behavior: a fresh
    in-memory ``PaperBroker`` every call — fine for hermetic tests, useless for
    a real daily schedule (no positions/cash survive across Prefect invocations).
    Passing a path makes this genuinely day-over-day: the broker resumes from
    :meth:`TradeDB.load_account`'s last snapshot (falling back to ``cash`` only
    on the very first call for this book) and persists the post-tick snapshot
    + submitted orders (:class:`TradeDB`, qs-1yp.3) before returning.

    Also loads/appends the book's persisted equity curve (:meth:`TradeDB.
    load_equity_curve` / ``save_equity_point``, qs-84th) around the tick and
    feeds it to :func:`place_book_orders` as ``equity_curve=``: without this,
    every fresh call only ever sees a single-point equity series (today's
    number), so ``MaxDrawdownStop``'s lookback window can never see real
    cross-day drawdown — the qs-84th book-drill found ProtectionManager wired
    into this path (qs-jl1) but functionally inert against drawdown once
    persistence (qs-1kr) was the only thing carried across calls.
    """
    store: Any | None = None
    db = TradeDB(trade_db_path) if trade_db_path is not None else None
    try:
        need_store = marks is None or (target_weights is None and panel is None)
        if need_store:
            syms = [f"{book.market}.{c}" for c in book.universe]
            fetch(syms, lookback_days=fetch_lookback_days)
            store = DuckDBStore()

        if marks is None:
            assert store is not None
            mark_syms = load_marks_from_store(book, store, field=mark_field)
            marks_str = {str(s): px for s, px in mark_syms.items()}
        else:
            marks_str = dict(marks)

        if target_weights is not None:
            weights_str = dict(target_weights)
        else:
            if panel is None:
                assert store is not None
                panel = load_close_panel(book, store)
            field = mark_field if mark_field in panel else book.mark_fields[0]
            frame = panel[field]
            if frame.empty:
                return RoutineResult(
                    name="book-rebalance",
                    ok=False,
                    n_output=0,
                    detail="empty panel — cannot resolve BookSpec weights",
                )
            ts = asof if asof is not None else pd.Timestamp(frame.index[-1])
            resolved = resolve_book_targets(book, panel, ts, field=field)
            if resolved is None:
                return RoutineResult(
                    name="book-rebalance",
                    ok=True,
                    n_output=0,
                    detail="BookSpec warm-up (target_weights returned None)",
                    data={"weights": {}},
                )
            weights_str = {s.code: w for s, w in resolved.items()}

        # qs-1kr: resume yesterday's (cash, positions) snapshot when persisted;
        # first-ever tick for this book (or no trade_db_path) starts fresh at cash.
        snapshot = db.load_account() if db is not None else None
        # qs-e1nu.8: ADR-0008's ONE venue switch, finally reachable from the ONE production
        # book routine. Both branches used to say `PaperBroker(...)` outright, so
        # `resolve_brokers` was unreachable from here and an operator who set
        # venue_mode=sandbox/live got a fully successful-looking in-memory simulation —
        # not a refusal, not an alert. A config error is reported (not raised) for the same
        # reason a HALT is: an escaping exception skips `publish_routine_alerts`.
        try:
            broker, clearance = _book_venue(book, cash=cash, snapshot=snapshot, db=db)
        except LiveBrokerConfigError as exc:
            return RoutineResult(
                name="book-rebalance",
                ok=False,
                n_output=0,
                detail=f"{book.name}: venue_mode={venue_mode()!r} rejected — no orders sent ({exc})",
                data={"book": book.name, "venue_mode": venue_mode(), "venue": "rejected"},
            )
        except BootReconcileHaltError as exc:
            return RoutineResult(
                name="book-rebalance",
                ok=False,
                n_output=0,
                detail=f"{book.name}: boot reconcile HALT — no orders sent ({exc})",
                data={"book": book.name, "boot_reconcile": "halt"},
            )
        # qs-84th: equity history BEFORE this tick (causal — excludes this tick's
        # own outcome), so a persisted MaxDrawdownStop gets real lookback across
        # calls instead of the single-point fallback rebalance_book falls back to.
        eq_hist = db.load_equity_curve() if db is not None else None
        # qs-jl1: the production book path must not be LESS safe than the
        # (now non-prod) SMA demo, which already injects this same manager (#444).
        tick = place_book_orders.fn(
            book,
            marks_str,
            weights_str,
            broker,
            now=now,
            manager=flow_protection_manager(),
            equity_curve=eq_hist,
            clearance=clearance,
            mark_field=mark_field,  # qs-rnyt: the moment is part of the order-id scope
        )
        pos = {str(p.symbol): p.qty for p in broker.positions()}
        acct = broker.account()
        logger.info(
            "Book {} equity={} cash={} positions={}",
            book.name,
            acct.equity,
            acct.cash,
            len(acct.positions),
        )
        if db is not None:
            db.save_account(acct.cash, broker.positions())
            db.save_equity_point(now or datetime.now(UTC), acct.equity)
            for order in tick.submitted:
                # qs-offm: book attribution — the only thing that made TWO books
                # accidentally sharing a trade_db_path indistinguishable before.
                db.record(order, book=book.name)
        # qs-ddil: tick.fills carries the three TCA prices and used to die with the process,
        # which is why the cost-drift patrol (qs-2cm8/#480) shipped with no data source. The
        # log is stamped with WHICH broker filled, so a downstream patrol can tell a venue
        # print from a slippage_bps knob (see quant.execution.fill_log).
        n_fills = 0
        if tick.fills:
            n_fills = append_fills(
                fill_log_path or default_fill_log_path(),
                tick.fills,
                source=broker_source(broker),
            )
        return RoutineResult(
            name="book-rebalance",
            ok=True,
            n_output=len(tick.submitted),
            detail=(
                f"{book.name}: submitted={len(tick.submitted)} "
                f"blocked={len(tick.blocked)} skipped={len(tick.skipped)}"
            ),
            data={
                "book": book.name,
                "positions": pos,
                "equity": acct.equity,
                "submitted": len(tick.submitted),
                "blocked": len(tick.blocked),
                "fills_logged": n_fills,
            },
        )
    finally:
        if store is not None:
            store.close()


@flow(name="daily-signal")
def daily_flow(
    symbols: list[str] | None = None,
    cash: float = 100_000.0,
    *,
    book: Any = None,
    marks: dict[str, float] | None = None,
    target_weights: dict[str, float] | None = None,
    panel: Any = None,
    asof: Any = None,
    mark_field: str = "close",
    now: Any = None,
    alert_path: str | Path = DEFAULT_ALERT_PATH,
    webhook_url: str | None = None,
    run_patrol: bool = True,
    decay_inputs: list[BookDecayInput] | None = None,
    decay_alert_path: str | Path = DEFAULT_DECAY_ALERT_PATH,
    calibration_inputs: list[BookCalibrationInput] | None = None,
    calibration_alert_path: str | Path = DEFAULT_CALIBRATION_ALERT_PATH,
    fetch_lookback_days: int = 400,
    trade_db_path: str | Path | None = None,
    fill_log_path: str | Path | None = None,
    cost_drift_alert_path: str | Path = DEFAULT_COST_DRIFT_ALERT_PATH,
    cost_drift_lookback_days: int = DEFAULT_COST_DRIFT_LOOKBACK_DAYS,
    raise_on_trading_failure: bool = False,
) -> list[RoutineResult]:
    """Trading path + optional patrol; always publishes routine results when patrol on.

    **Production**: pass ``book=BookSpec(...)`` (optionally inject ``marks`` /
    ``target_weights`` / ``panel`` for hermetic runs). Rebalance goes through
    ``LiveEngine.tick``. ``book``/``panel``/``asof``/``now`` are typed as ``Any``
    so Prefect's parameter JSON schema does not choke on ``WeightFn`` callables.

    ``trade_db_path`` (qs-1kr): when set, the book path resumes/persists its
    (cash, positions) snapshot via :class:`~quant.execution.trade_db.TradeDB` at
    that sqlite path, so a real cron/Prefect schedule (a fresh process each
    call) actually compounds day-over-day instead of restarting at ``cash``
    every time. ``None`` (default) keeps the pre-qs-1kr fresh-broker-per-call
    behavior — unchanged for hermetic tests / one-shot runs.

    ``symbols`` alone, without ``book=``, is a caller error (raises) rather than a silent
    fallback: a scheduled deployment that forgot ``book=`` must fail loud. ``symbols`` still
    overrides the patrol universe when ``book=`` is set (default: the book's own universe).

    When ``decay_inputs`` is supplied (promoted books + their paper/live streams), the
    ``promoted-decay`` patrol runs alongside ``data-health``: each book's DecayReport is
    appended to ``decay_alert_path`` and a summary joins the routine alert stream.

    ``fill_log_path`` (qs-ddil): where the book path appends its realized :class:`FillTCA`
    records, and where the always-on ``cost-drift`` patrol reads them back from.
    ``None`` (default) resolves ``$QUANT_FILL_LOG`` else ``research/ops/fills.jsonl`` at call
    time — per call, not at import, so the test suite can redirect it away from the desk's
    real cost sample. Paper-broker fills are logged but never counted as a cost *measurement*
    (see :mod:`quant.execution.fill_log`).

    When ``calibration_inputs`` is supplied (book panels for F1 predicted↔realized),
    the ``risk-calibration`` patrol emits :class:`~quant.risk.calibration_patrol.CalibrationReport`
    lines to ``calibration_alert_path`` and a summary joins the routine stream.

    ``raise_on_trading_failure`` (qs-e1nu.8): raise :class:`TradingHaltedError` — turning
    the Prefect run Failed — when the trading half sent nothing (boot-reconcile HALT,
    rejected ``venue_mode``, …). Default ``False`` keeps the return-results contract; the
    flow-level ``flow-summary`` ERROR alert fires either way. See
    :func:`summarize_trading_failures` for why the default is not the other one.
    """
    results: list[RoutineResult] = []
    book_spec: BookSpec | None = book
    panel_map: Mapping[str, pd.DataFrame] | None = panel
    asof_ts: pd.Timestamp | None = asof
    now_dt: datetime | None = now

    if book_spec is not None:
        if not isinstance(book_spec, BookSpec):
            raise TypeError(f"book must be BookSpec, got {type(book_spec).__name__}")
        results.append(
            _run_book_path(
                book_spec,
                cash=cash,
                marks=marks,
                target_weights=target_weights,
                panel=panel_map,
                asof=asof_ts,
                mark_field=mark_field,
                now=now_dt,
                fetch_lookback_days=fetch_lookback_days,
                trade_db_path=trade_db_path,
                fill_log_path=fill_log_path,
            )
        )
        patrol_symbols = symbols or [f"{book_spec.market}.{c}" for c in book_spec.universe]
    else:
        raise ValueError("daily_flow requires book=BookSpec(...)")

    if run_patrol:
        results.append(run_data_health(patrol_symbols))
        results.append(run_cross_source_reconcile(patrol_symbols))
        # Always run DecayMonitor channel so Prefect/cron daily makes breaches visible.
        results.append(
            run_promoted_decay(
                list(decay_inputs or []),
                alert_path=decay_alert_path,
                webhook_url=webhook_url,
            )
        )
        # qs-ddil: always-on like promoted-decay — the desk must be able to tell "cost is in
        # band" from "nobody re-estimated it". Reads the fill log the book path just appended
        # to, so it works from a cold Prefect process. Report-only: never rewrites a tier.
        results.append(
            run_cost_drift(
                fill_log_path=fill_log_path,
                alert_path=cost_drift_alert_path,
                lookback_days=cost_drift_lookback_days,
            )
        )
        if calibration_inputs:
            results.append(
                run_risk_calibration(calibration_inputs, alert_path=calibration_alert_path)
            )
    results.extend(summarize_trading_failures(results))
    publish_routine_alerts(results, alert_path=alert_path, webhook_url=webhook_url)
    if raise_on_trading_failure and any(r.name == FLOW_SUMMARY_ROUTINE for r in results):
        # after publishing, never before: the alert stream is the durable record, and a
        # raise that skipped it would trade one blind spot for a worse one.
        raise TradingHaltedError(next(r.detail for r in results if r.name == FLOW_SUMMARY_ROUTINE))
    return results
