"""run_track — deterministic paper-track replay of a :class:`BookSpec`.

The replay drives the FULL live path (``LiveEngine.tick`` → ``BrokerRouter`` →
``RiskManager`` → ``PaperBroker``) over every mark point of every bar, then
reconciles the realized stream against the vectorized expected stream (same
weights, central-cost accounting) and persists the track three-piece set
(``equity.csv`` / ``target_<date>.csv`` / ``reconcile.txt``) under
``<out_root>/<book>/``. Re-running the same window regenerates the past
byte-for-byte; extending ``end`` appends — a forward track record.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.backtest.metrics import BacktestResult, compute_metrics
from quant.broker.paper import PaperBroker
from quant.config import market_config
from quant.core.cadence import Cadence
from quant.core.clock import daily_periods_per_year
from quant.core.cost_model import cost_bps
from quant.core.symbols import Symbol
from quant.data.storage.base import BarStore
from quant.execution.boot_reconcile import BootClearance
from quant.execution.broker_factory import (
    LiveBrokerConfigError,
    resolve_brokers,
    venue_mode,
)
from quant.execution.drift_attribution import DriftAttribution, attribute_drift
from quant.execution.engine import LiveEngine
from quant.execution.protections import ProtectionContext, ProtectionManager, protected_tick
from quant.execution.risk import pretrade_gateway
from quant.execution.router import BrokerRouter
from quant.execution.tca import FillTCA
from quant.execution.wallets import Wallets
from quant.experiment.reconcile import ReconcileResult, reconcile
from quant.experiment.replay_decisions import mark_dates
from quant.papertrack.spec import BookSpec

DEFAULT_OUT_ROOT = Path("research/paper_track")


@dataclass
class TrackResult:
    """One replay of a book: the realized track, its paper twin, and their gap."""

    book: str
    equity: pd.Series  # realized equity, MultiIndex (ts, mark)
    weights: pd.DataFrame  # target weights at each rebalance mark
    # What the book actually HELD after each tick. `weights` says what was asked for; only this
    # says what was achieved, and their difference is the exposure gap the attribution reports
    # as `unfilled` instead of burying in `residual`.
    realized_weights: pd.DataFrame
    live_returns: pd.Series  # equity.pct_change() over the mark sequence
    expected_returns: pd.Series  # vectorized same-weights stream at expected_fee_bps
    reconcile: ReconcileResult  # live vs expected (the execution-mechanics gap)
    metrics: BacktestResult  # realized-track metrics (Sharpe/CAGR/MaxDD...)
    periods_per_year: int  # mark intervals per year (daily calendar x marks/bar)
    out_dir: Path | None  # where the three-piece set was written (None = not persisted)
    fills: list[FillTCA]  # decision/arrival/fill three prices for cost_profiles backfill
    # WHY the gap exists, not only how big it is. reconcile() measures; this names the cause,
    # and the two point at opposite actions -- slippage is fixed by trading differently, a
    # residual means the edge decayed and no execution change helps. None when the streams do
    # not overlap at all (nothing to attribute).
    drift: DriftAttribution | None = None


def load_field_panels(
    spec: BookSpec,
    start: datetime,
    end: datetime,
    store: BarStore,
) -> dict[str, pd.DataFrame]:
    """Build one aligned ``(date x symbol)`` panel per mark field from a bar store.

    Reads the store only (never the network — provisioning the replica is the
    caller's job, e.g. ``ensure_remote_baseline()``), so a replay is
    deterministic by construction. Symbols with no stored bars are dropped, the
    old harness's behavior."""
    lo, hi = pd.Timestamp(start), pd.Timestamp(end)
    frames: dict[str, pd.DataFrame] = {}
    for code in spec.universe:
        df = store.read_bars(Symbol.parse(f"{spec.market}.{code}"), "1d")
        if df.empty:
            continue
        df = df.set_index("ts").sort_index()
        frames[code] = df[(df.index >= lo) & (df.index <= hi)]
    panels: dict[str, pd.DataFrame] = {}
    for field in spec.mark_fields:
        panels[field] = pd.DataFrame({code: df[field] for code, df in frames.items()}).sort_index()
    return panels


def _replay(
    spec: BookSpec,
    panel: Mapping[str, pd.DataFrame],
    dates: pd.DatetimeIndex,
    *,
    manager: ProtectionManager | None = None,
) -> tuple[pd.Series, pd.DataFrame, list[FillTCA], pd.DataFrame]:
    """Drive LiveEngine over every (bar, mark field) tick; return (equity, weight rows, fills).

    ``manager=None`` (default) skips locks — same opt-in convention as
    ``daily.rebalance_book``. When set, each tick's
    ``ProtectionContext`` uses the equity built up so far *this replay* (not a
    single-point fallback), so ``MaxDrawdownStop`` gets real multi-tick history
    within one ``run_track`` call (qs-jl1)."""
    brokers = resolve_brokers(
        spec.market, initial_cash=spec.initial_cash, slippage_bps=spec.slippage_bps
    )
    broker = brokers[0]
    if not isinstance(broker, PaperBroker):
        raise LiveBrokerConfigError(
            f"papertrack replay drives the injected-marks paper simulation; "
            f"venue_mode={venue_mode()!r} needs the live market-data feed path "
            f"(qs-lve.10), not yet wired"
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
        # qs-e1nu.1: the isinstance guard above makes this provably a PaperBroker this
        # function constructed itself, so there is no external venue that could have
        # drifted since a previous run — the named exemption says that out loud instead
        # of running a reconcile whose answer is fixed by construction.
        clearance=BootClearance.for_simulated_venue(
            "papertrack replay: in-process PaperBroker over injected marks"
        ),
    )
    wallets: Wallets | None = spec.wallets.build() if spec.wallets is not None else None
    symbol_of = {c: Symbol.parse(f"{spec.market}.{c}") for c in spec.universe}

    targets: dict[Symbol, float] = {}
    prev_bar: pd.Timestamp | None = None
    eq_index: list[tuple[pd.Timestamp, str]] = []
    eq_values: list[float] = []
    wrows: dict[tuple[pd.Timestamp, str], dict[str, float]] = {}
    # What the book ACTUALLY held after each tick, as weights. The target rows above say what
    # was asked for; only these say what was achieved, and the difference is the exposure gap
    # that would otherwise land in the attribution's residual (qs path-perturbation).
    rrows: dict[tuple[pd.Timestamp, str], dict[str, float]] = {}
    fills: list[FillTCA] = []
    for asof in dates:
        # Replay clock: risk (rate windows etc.) must run on simulated bar time,
        # not wall clock. Panels may carry a naive index — normalize to UTC-aware
        # so risk.check never mixes naive/aware datetimes in its deque arithmetic.
        now = asof.tz_localize("UTC") if asof.tzinfo is None else asof
        for field in spec.mark_fields:
            rebalanced = False
            if spec.schedule.fires(prev_bar, asof, field):
                new = spec.target_weights(panel, asof, field)
                if new is not None:  # None = keep current targets (warm-up)
                    targets = {symbol_of[c]: w for c, w in new.items()}
                    rebalanced = True
            # Capital policy in front of the tick (freqtrade wallets composition):
            # shrink-only size_targets; never lever up. Record *sized* weights so
            # the expected stream matches the live path's capital policy.
            if wallets is not None:
                effective = wallets.size_targets(targets, router.account())
            else:
                effective = targets
            if rebalanced:
                wrows[(asof, field)] = {s.code: w for s, w in effective.items()}
            row = panel[field].loc[asof]
            held = {p.symbol.code for p in router.positions()}
            marks = {
                symbol_of[c]: float(row[c])
                for c in held | {s.code for s in effective}
                if c in row.index and pd.notna(row[c]) and row[c] > 0
            }
            ctx: ProtectionContext | None = None
            candidates: list[str] | None = None
            if manager is not None:
                # Equity built up so far THIS replay (causal: excludes this tick's
                # own outcome) — real history, not the single-point fallback
                # daily.rebalance_book needs across-call.
                # ctx.now MUST match eq_index's own tz-convention (asof, whatever
                # the panel gave us — often tz-naive for CN books), NOT the
                # RiskManager-only forced-UTC `now`: MaxDrawdownStop.evaluate does
                # eq.index >= ctx.now - lookback, and comparing an asof-typed
                # (possibly naive) index against a forced-aware Timestamp raises
                # TypeError ("Cannot compare tz-naive and tz-aware datetime-like
                # objects") the first time the lookback window is non-empty —
                # i.e. every book with a tz-naive panel index crashes as soon as
                # a manager is wired in (found re-running paper-track post qs-jl1).
                eq = pd.Series(eq_values, index=[ts for ts, _ in eq_index], name="equity")
                ctx = ProtectionContext(now=asof, equity=eq)
                candidates = sorted({*(str(s) for s in marks), *(str(s) for s in effective)})
            # fee_bps=spec.expected_fee_bps: None resolves the SAME measured cost as
            # the vectorized expected stream (cost_scenario); an explicit override
            # (e.g. 0.0 for a frictionless synthetic spec) pins BOTH streams to the
            # same rate so the live-vs-expected reconcile stays an execution-mechanics
            # gap, never a cost-assumption mismatch (qs-6b3).
            tick = protected_tick(
                engine,
                manager,
                marks=marks,
                target_weights=effective,
                ctx=ctx,
                candidates=candidates,
                now=now,
                scenario=spec.cost_scenario,
                fee_bps=spec.expected_fee_bps,
            )
            fills.extend(tick.fills)
            eq_index.append((asof, field))
            acct = router.account()
            eq_values.append(acct.equity)
            eq_now = acct.equity or 1.0
            rrows[(asof, field)] = {
                p.symbol.code: (p.qty * float(marks.get(p.symbol, p.avg_price))) / eq_now
                for p in router.positions()
            }
        prev_bar = asof

    index = pd.MultiIndex.from_tuples(eq_index, names=["ts", "mark"])
    equity = pd.Series(eq_values, index=index, name="equity")
    # NOTE not DataFrame.from_dict: it silently drops rows whose value is {} —
    # and a flatten-to-cash rebalance (an overnight book at the open) is exactly {}.
    rindex = pd.MultiIndex.from_tuples(list(rrows), names=["ts", "mark"])
    realized = pd.DataFrame(list(rrows.values()), index=rindex, columns=list(spec.universe)).fillna(
        0.0
    )
    windex = pd.MultiIndex.from_tuples(list(wrows), names=["ts", "mark"])
    weights = pd.DataFrame(list(wrows.values()), index=windex, columns=list(spec.universe)).fillna(
        0.0
    )
    return equity, weights, fills, realized


def _mark_prices(
    spec: BookSpec, panel: Mapping[str, pd.DataFrame], dates: pd.DatetimeIndex
) -> pd.DataFrame:
    """Interleave the field panels into one price frame over the mark sequence
    (rows ordered date-major, then ``mark_fields`` session order within the bar)."""
    fields = spec.mark_fields
    cols = list(spec.universe)
    arr = np.empty((len(dates) * len(fields), len(cols)))
    for j, field in enumerate(fields):
        arr[j :: len(fields)] = (
            panel[field].reindex(index=dates, columns=cols).to_numpy(dtype=float)
        )
    index = pd.MultiIndex.from_product([dates, list(fields)], names=["ts", "mark"])
    return pd.DataFrame(arr, index=index, columns=cols)


def _expected_returns(
    spec: BookSpec,
    panel: Mapping[str, pd.DataFrame],
    weights: pd.DataFrame,
    dates: pd.DatetimeIndex,
) -> pd.Series:
    """The paper twin: same rebalance weights, vectorized accounting, flat one-way
    cost on turnover — what the book was promoted on, to reconcile the live path
    against."""
    prices = _mark_prices(spec, panel, dates)
    w = weights.reindex(prices.index).ffill().fillna(0.0)
    rets = prices.pct_change(fill_method=None)
    fee = (
        spec.expected_fee_bps
        if spec.expected_fee_bps is not None
        else cost_bps(spec.market, spec.cost_scenario)
    ) / 1e4
    cost = w.diff().abs().sum(axis=1) * fee
    return ((w.shift(1) * rets).sum(axis=1) - cost).dropna()


def periods_per_year_for(spec: BookSpec) -> int:
    """Mark intervals per year: the market's real daily calendar times marks per bar.

    ``run_track`` IS the daily reconcile-tick replay (qs-lve.12 cadence ``daily``).
    An intraday book is refused rather than annualized on the daily calendar — doing
    that would inflate a minute book's Sharpe by ~sqrt(97_740/252) ≈ 20x. The
    event-driven replay for finer cadences is qs-lve.13.
    """
    cadence = spec.resolved_cadence
    if cadence is not Cadence.DAILY:
        raise NotImplementedError(
            f"book {spec.name!r} declares cadence {cadence.value!r}, but run_track is the "
            "DAILY reconcile-tick replay (LiveEngine.tick, one mark per bar). Annualizing "
            "it on the daily calendar would silently inflate its Sharpe. The event-driven "
            "replay for minute/second/tick books is qs-lve.13 — see "
            "docs/architecture/live-and-event-driven.md section 4."
        )
    calendar = str(market_config(spec.market).get("calendar", ""))
    return daily_periods_per_year(calendar) * len(spec.mark_fields)


def _persist(spec: BookSpec, out_root: Path, result: TrackResult) -> Path:
    """Write the committed three-piece track set under ``<out_root>/<book>/``.

    Everything is regenerated from the deterministic replay, so a re-run over the
    same window is byte-identical and extending ``end`` only appends: the files
    behave like an append-only forward track record under git."""
    out = out_root / spec.name
    out.mkdir(parents=True, exist_ok=True)

    eq = result.equity
    eq_df = pd.DataFrame(
        {
            "ts": [ts.date().isoformat() for ts, _ in eq.index],
            "mark": [mark for _, mark in eq.index],
            "equity": eq.to_numpy(),
            "ret": eq.pct_change(fill_method=None).to_numpy(),
        }
    )
    eq_df.to_csv(out / "equity.csv", index=False)

    # latest non-flat rebalance = the book to hold right now (an overnight book's
    # last row may be the open-tick flatten; the actionable targets are the close's)
    live_rows = result.weights[result.weights.abs().sum(axis=1) > 0]
    if not live_rows.empty:
        latest = live_rows.iloc[-1]
        latest = latest[latest.abs() > 0].rename("weight")
        latest.index.name = "symbol"
        asof_ts: pd.Timestamp = live_rows.index[-1][0]
        latest.to_csv(out / f"target_{asof_ts.date()}.csv")

    m = result.metrics
    rc = result.reconcile
    last_ts: pd.Timestamp = eq.index[-1][0]
    with (out / "reconcile.txt").open("w") as f:
        f.write(f"as_of={last_ts.date()}  book={spec.name}\n")
        f.write(
            f"paper-track (LiveEngine execution path): Sharpe {m.sharpe:.2f}  "
            f"CAGR {m.cagr:+.2%}  MaxDD {m.max_drawdown:.2%}  final ${eq.iloc[-1]:,.0f}\n"
        )
        for k, v in rc.summary().items():
            f.write(f"reconcile.{k}={v:.4f}\n")
    return out


def run_track(
    spec: BookSpec,
    start: datetime | None = None,
    end: datetime | None = None,
    *,
    store: BarStore | None = None,
    panel: Mapping[str, pd.DataFrame] | None = None,
    out_root: Path | None = DEFAULT_OUT_ROOT,
    manager: ProtectionManager | None = None,
) -> TrackResult:
    """Replay ``spec`` over [start, end] and reconcile live vs expected.

    Data comes either from ``store`` (a provisioned :class:`BarStore` replica;
    ``start``/``end`` slice it) or from a pre-built ``panel`` of mark-field
    frames (fornax-side books whose panels don't live in a BarStore). Pass
    ``out_root=None`` to skip persistence.

    ``manager=None`` (default) is backward-compatible: no protection locks, same
    as before qs-jl1. Pass a :class:`~quant.execution.protections.ProtectionManager`
    (e.g. :func:`~quant.execution.protections.default_live_protections`) for the
    production entrypoint — ``run_track`` IS that entrypoint for papertrack (there
    is no separate flow wrapper the way ``daily_flow`` wraps the book path), so
    the caller (a ``research/paper_track*.py`` script) opts in explicitly."""
    if panel is None:
        if store is None or start is None or end is None:
            raise ValueError("run_track needs either a pre-built panel or (store, start, end)")
        panel = load_field_panels(spec, start, end, store)
    dates = mark_dates(panel, spec.mark_fields)
    equity, weights, fills, realized = _replay(spec, panel, dates, manager=manager)
    expected = _expected_returns(spec, panel, weights, dates)
    live = equity.pct_change(fill_method=None).dropna()
    ppy = periods_per_year_for(spec)
    rc = reconcile(live, expected, periods_per_year=ppy)
    drift = _attribute(spec, live, expected, fills, ppy, realized, weights, panel)
    metrics = compute_metrics(equity, periods_per_year=ppy)
    result = TrackResult(
        book=spec.name,
        equity=equity,
        weights=weights,
        realized_weights=realized,
        live_returns=live,
        expected_returns=expected,
        reconcile=rc,
        metrics=metrics,
        periods_per_year=ppy,
        out_dir=None,
        fills=fills,
        drift=drift,
    )
    if out_root is not None:
        result.out_dir = _persist(spec, out_root, result)
    return result


def _exposure_gap_returns(
    realized: pd.DataFrame,
    targets: pd.DataFrame,
    panel: Mapping[str, pd.DataFrame],
    field: str,
) -> pd.Series:
    """Per-period return of (what paper held) minus (what live actually held).

    Cost changes the execution PATH, not just the level: a slipped fill shifts the achieved
    quantity, which shifts the next delta, which flips trade/skip near the rebalance band. The
    live book therefore holds something genuinely different from its vectorised twin. That is
    an EXPOSURE difference -- which ``unfilled`` already names -- and leaving it uncomputed is
    what pushed it into ``residual``, the bucket labelled alpha decay."""
    close = panel[field]
    rets = close.pct_change(fill_method=None).fillna(0.0)
    tgt = targets.droplevel("mark") if "mark" in (targets.index.names or []) else targets
    real = realized.droplevel("mark") if "mark" in (realized.index.names or []) else realized
    tgt = tgt[~tgt.index.duplicated(keep="last")].reindex(close.index).ffill().fillna(0.0)
    real = real[~real.index.duplicated(keep="last")].reindex(close.index).ffill().fillna(0.0)
    cols = [c for c in tgt.columns if c in rets.columns]
    # Held through the period, so the gap earns the NEXT bar's return (shift avoids crediting
    # a difference with the move that produced it).
    # Sign: every bucket is a contribution to (live - paper). Holding LESS than paper of a
    # rising asset makes live earn less, so the contribution is (live_w - paper_w) x return,
    # not the other way round. Getting this backwards leaves a residual of twice the gap
    # while still looking "stable" across slippage -- stable and wrong.
    gap = (real[cols] - tgt[cols]).shift(1).fillna(0.0)
    return (gap * rets[cols]).sum(axis=1)


def _attribute(
    spec: BookSpec,
    live: pd.Series,
    expected: pd.Series,
    fills: list[FillTCA],
    periods_per_year: int,
    realized: pd.DataFrame | None = None,
    targets: pd.DataFrame | None = None,
    panel: Mapping[str, pd.DataFrame] | None = None,
) -> DriftAttribution | None:
    """Join the fills this track already collected onto the gap it already measured.

    ``attribute_drift`` keys fills by the period they happened in, so a fill with no timestamp
    cannot be placed and is dropped -- deliberately, since guessing a period would move a real
    cost onto the wrong day and, at a rebalance boundary, into the wrong side of the gap.
    ``capital`` is the book's declared starting cash: the bps-to-return conversion is only
    meaningful against the base the weights were sized on."""
    if live.empty or expected.empty:
        return None
    by_ts: dict[Any, list[FillTCA]] = {}
    for f in fills:
        if f.ts is None:
            continue
        by_ts.setdefault(pd.Timestamp(f.ts), []).append(f)
    unfilled: dict[Any, float] | None = None
    if realized is not None and targets is not None and panel is not None:
        try:
            gap = _exposure_gap_returns(realized, targets, panel, spec.mark_fields[0])
            unfilled = {ts: float(v) for ts, v in gap.items()}
        except (KeyError, ValueError):
            unfilled = None  # an unmeasurable gap must not be reported as a measured zero
    try:
        return attribute_drift(
            live,
            expected,
            fills=by_ts,
            capital=float(spec.initial_cash),
            unfilled=unfilled,
            periods_per_year=periods_per_year,
        )
    except ValueError:
        # No overlap between the streams — reconcile() already reports that condition; an
        # attribution of an undefined gap would be a number with no referent.
        return None
