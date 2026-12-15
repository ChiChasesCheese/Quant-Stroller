"""LiveEngine — a single reconcile *tick*, the cross-sectional analog of
freqtrade's ``FreqtradeBot.process()`` loop.

freqtrade's bot wakes on a throttle, refreshes data, and for each pair decides
enter/exit, sizes via wallets, checks protections, and submits to the exchange.
We do the portfolio-native version: a tick takes the current marks and a desired
**target weight per symbol**, reconciles them against the broker's actual
positions, sizes each delta off live account equity, runs the same pre-trade
``RiskManager`` the daily flow uses, and submits through the ``BrokerRouter``.

Dry-run vs live is just *which broker is behind the router* (``PaperBroker`` for
dry-run, a real ``BaseBroker`` for live), resolved once in
``quant.execution.broker_factory`` from ``venue_mode`` (ADR-0008) — the reconcile
logic is identical, so what you validate on paper is exactly what runs live. That
is the ONLY paper↔live seam: this class carries no ``dry_run`` flag, because an
engine-level flag would be a second, silent one (qs-v7m0). The throttle/scheduling
is left to the caller (a Prefect flow or cron); this class is the one honest tick.

Every filled order is recorded as a :class:`~quant.execution.tca.FillTCA` with
the classical three prices (decision / arrival / fill) so PaperTrack can
aggregate realized costs back into ``cost_profiles.csv``.

The outer while/cron heartbeat + fill journal live in
``quant.execution.heartbeat.LiveHeartbeat`` / ``quant.execution.trade_db.TradeDB``;
this class remains the one honest tick.

Optional ``AcBatchConfig`` wires the orphan Almgren-Chriss schedule
(``optimal_execution_trajectory``) so a large |delta| becomes multi-tick child
orders (slice sum = parent delta; risk-neutral ≈ TWAP). Distinct from qs-lop
(TCA three-price fill → cost_profiles).

Sizing/cost enforcement (qs-6b3): every target is rounded to the market's board
lot (``quant.portfolio.sizing.target_shares``, ``lot`` from ``instrument_spec`` —
A-share ``cn.stock`` = 100) and every fill is charged the market's measured
one-way cost (``quant.core.cost_model.resolve_fee_bps``, the same seam the
research gate/backtest engine use) via the broker's optional ``charge_fee``
duck-typed hook — mirroring the existing optional ``set_mark`` hook. This is
the ONE seam: previously only ``backtest/book_engine.py`` and
``portfolio/sizing.py`` enforced lot/cost; the live/paper path had neither.
Both are mandatory by default (``fee_bps=None`` resolves the market's real
measured cost) — an explicit ``fee_bps=`` override (0.0 or otherwise) is the
only opt-out, and is for hermetic frictionless-mechanics tests, never a silent
production default.
"""

from __future__ import annotations

import hashlib
import math
import uuid
from dataclasses import dataclass, field
from datetime import datetime

from loguru import logger

from quant.core.symbols import Symbol
from quant.core.types import Order, OrderSide, OrderStatus, OrderType
from quant.execution.boot_reconcile import BootClearance
from quant.execution.optimal_execution import optimal_execution_trajectory
from quant.execution.policy import ExecutionPolicy
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter
from quant.execution.tca import FillTCA
from quant.portfolio.sizing import target_shares

_QTY_EPS = 1e-12


#: Fraction of cash held back when sizing a BUY. The fill price exceeds the mark by the venue's
#: slippage and a fee is charged after it, neither of which the engine can read from the broker
#: interface. Sizing to the last cent therefore produces the rejection this trimming exists to
#: prevent. 0.5% is generous next to realistic slippage (1-30 bps) and costs a rounding
#: remainder of exposure.
_CASH_HEADROOM = 0.005


def _affordable_qty(qty: float, mark: float, broker: object, lot: float) -> float:
    """Trim a BUY to what the account can pay for, rounded down to a whole lot.

    Returns 0.0 when not even one lot is affordable -- the caller reports that rather than
    submitting an order the venue will refuse."""
    account = getattr(broker, "account", None)
    if not callable(account) or mark <= 0:
        return qty
    try:
        cash = float(account().cash)
    except Exception:  # a broker that cannot answer must not silently block trading
        return qty
    budget = cash * (1.0 - _CASH_HEADROOM)
    if qty * mark <= budget:
        return qty
    lots = math.floor(budget / (mark * lot)) if lot > 0 else 0.0
    return max(0.0, float(lots) * lot)


def _lot_size(market_full: str) -> float:
    """Board lot for ``market_full`` (``instrument_spec``); 0.0 (fractional, no
    rounding) for a market with no ``config/markets/*.yaml`` entry at all — never
    crashes a tick over an unconfigured/experimental market."""
    try:
        from quant.core.instruments import instrument_spec

        return instrument_spec(market_full).lot_size
    except Exception:
        logger.warning(
            "qs-6b3: no lot_size config for market {!r} — no rounding applied", market_full
        )
        return 0.0


def _resolve_cost_bps(
    market_full: str, scenario: str, fee_bps: float | None, notional: float
) -> float:
    """The live-fill cost, in bps — the SAME seam (``resolve_fee_bps``) the
    research/backtest cost gate reads, so live never silently under-charges."""
    try:
        from quant.core.cost_model import resolve_fee_bps

        return float(
            resolve_fee_bps(fee_bps, market=market_full, scenario=scenario, notional=notional)
        )
    except Exception:
        logger.warning("qs-6b3: no cost config for market {!r} — zero cost applied", market_full)
        return 0.0


@dataclass(frozen=True)
class AcBatchConfig:
    """When |delta| notional exceeds ``large_notional``, slice via Almgren-Chriss.

    Child sizes come from ``optimal_execution_trajectory``; risk_aversion=0 → TWAP.
    Remaining slices are drained on subsequent ``tick`` calls for the same symbol.
    """

    large_notional: float
    n_periods: int = 5
    volatility: float = 0.02
    temporary_impact: float = 1e-6
    risk_aversion: float = 0.0
    horizon: float = 1.0


@dataclass
class _PendingChildren:
    """Remaining AC child qtys for one symbol (signed: +buy / -sell)."""

    slices: list[float]


@dataclass
class TickResult:
    """Outcome of one reconcile tick."""

    submitted: list[Order] = field(default_factory=list)
    blocked: list[tuple[Order, str]] = field(default_factory=list)
    # The VENUE refused (insufficient cash, bad tick size, halt) — distinct from `blocked`
    # (our risk manager refused) and `skipped` (below the rebalance band). Without this a
    # reject was reported nowhere: not filled, not blocked, not skipped, just absent, so a
    # book could fail to establish half its positions and the tick still read as normal.
    rejected: list[tuple[Order, str]] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    locked: list[str] = field(default_factory=list)
    fills: list[FillTCA] = field(default_factory=list)
    equity: float = 0.0


def decision_client_id(scope: str, tick_seq: int, key: str) -> str:
    """The order id for one decision: (scope, tick, symbol) (qs-rnyt).

    ``scope`` names the run that owns the decisions, ``tick_seq`` counts ticks within that
    run, ``key`` is the symbol. Different decisions get different ids, so the venue and the
    local journal can tell a retry from a new order; the same decision re-derived (same
    scope, same tick, same symbol) gets the same id, which is what lets a re-run recognise
    an order it already sent. The format, ``q`` + 24 hex characters, is alphanumeric and
    25 long, inside every venue's limit (OKX ``clOrdId``: 1-32 alphanumerics; Alpaca
    ``client_order_id``: at most 128 characters).
    """
    digest = hashlib.blake2b(f"{scope}|{tick_seq}|{key}".encode(), digest_size=12)
    return f"q{digest.hexdigest()}"


@dataclass
class LiveEngine:
    """Reconcile target weights against live positions in a single tick.

    ``min_trade_notional`` is a rebalance band: deltas worth less than it are
    skipped, so tiny weight drift does not churn the book (freqtrade avoids this
    via order minimums + ``adjust_trade_position``; we do it with one band).

    Optional ``policy`` (:class:`ExecutionPolicy`) plans MARKET vs LIMIT via
    ``plan_order`` — default None keeps legacy MARKET-only ticks.

    ``ac_batch`` (optional): large |delta| → Almgren-Chriss schedule → one child
    order per tick until drained.

    ``tick(..., scenario=, fee_bps=)`` (qs-6b3): every target is rounded to the
    symbol's market board lot and every fill is charged the market's measured cost
    by default — mandatory, not opt-in. ``fee_bps=None`` (default) resolves the
    real cost from ``cost_profile(symbol.market_full).scenario(scenario)``;
    passing an explicit ``fee_bps`` (e.g. 0.0) is the only way to bypass it, for
    hermetic mechanics-only tests — never silent.

    There is deliberately no ``dry_run`` knob (qs-v7m0): paper↔live is the broker
    behind the router, and "submit nothing" is ``risk.halt(...)``. A tick always
    really submits to whatever broker it was handed.

    ``clearance`` (qs-e1nu.1) is a REQUIRED keyword field with no default: a
    :class:`~quant.execution.boot_reconcile.BootClearance` is minted only by
    ``require_aligned_boot`` (a real venue reconcile) or by the named
    ``BootClearance.for_simulated_venue`` exemption, so an engine that never asked
    the venue what it holds is not a discouraged state — it is an unconstructible
    one. Before this, ``require_aligned_boot`` was a correct, tested gate with ZERO
    production callers and ``tick()`` had no boot check at all, so a restart's first
    order was sent on top of whatever local state happened to survive the crash.
    Keyword-only so it cannot be supplied by accident through positional drift, and
    so the field order of the existing knobs is untouched.
    """

    router: BrokerRouter
    risk: RiskManager
    clearance: BootClearance = field(kw_only=True)
    min_trade_notional: float = 0.0
    policy: ExecutionPolicy | None = None
    ac_batch: AcBatchConfig | None = None
    # qs-rnyt: order ids are per decision (see :func:`decision_client_id`). A caller that
    # can name its run passes ``client_id_scope`` so a re-run derives the same ids (the
    # daily book path: book, moment and pinned decision time); ``None`` draws a random
    # scope per engine, which keeps every id unique but not reproducible across processes.
    # The tick counter restarts at 0 in every engine, so a pinned scope must name one
    # tick, or one engine lifetime whose ticks always come in the same order.
    client_id_scope: str | None = field(default=None, kw_only=True)
    _pending: dict[str, _PendingChildren] = field(default_factory=dict, repr=False)
    _scope: str = field(default="", init=False, repr=False)
    _tick_seq: int = field(default=0, init=False, repr=False)

    def __post_init__(self) -> None:
        self._scope = self.client_id_scope or uuid.uuid4().hex

    def tick(
        self,
        marks: dict[Symbol, float],
        target_weights: dict[Symbol, float],
        locked: set[str] | None = None,
        now: datetime | None = None,
        *,
        scenario: str = "central",
        fee_bps: float | None = None,
    ) -> TickResult:
        # 1. Push marks so positions are valued and (paper) fills have a price.
        marks_by_key = {str(s): px for s, px in marks.items()}
        for sym, px in marks.items():
            broker = self.router.for_symbol(sym)
            set_mark = getattr(broker, "set_mark", None)
            if callable(set_mark):
                set_mark(sym, px)

        # 2. Snapshot account + current positions.
        account = self.router.account()
        equity = account.equity
        current_qty = {str(p.symbol): p.qty for p in self.router.positions()}
        held_marks = {str(p.symbol): p.market_price for p in self.router.positions()}

        # 3. Plan = every symbol we want OR currently hold (held but untargeted -> liquidate).
        plan: dict[str, tuple[Symbol, float]] = {str(s): (s, w) for s, w in target_weights.items()}
        for p in self.router.positions():
            plan.setdefault(str(p.symbol), (p.symbol, 0.0))

        result = TickResult(equity=equity)
        tick_seq = self._tick_seq
        self._tick_seq += 1

        # 4. Reconcile in a deterministic order (stable replay / testability).
        for key in sorted(plan):
            sym, weight = plan[key]
            mark = marks_by_key.get(key) or held_marks.get(key)
            if mark is None or mark <= 0:
                result.skipped.append(key)
                continue

            cur = current_qty.get(key, 0.0)
            lot = _lot_size(sym.market_full)
            target_qty = target_shares(equity, weight, mark, lot=lot)
            residual = target_qty - cur

            # The rebalance band gates *starting* a trade, not each already-committed
            # AC child: once a schedule is in flight the remaining residual naturally
            # shrinks tick by tick down to the size of the final slice, so re-applying
            # the band per-tick would silently orphan the tail of every batch (or, if
            # applied to the child qty instead, could drop an in-flight slice outright)
            # — either way breaking slice-sum == parent-delta with no error signal.
            pending = self._pending.get(key)
            in_flight = pending is not None and bool(pending.slices)
            if not in_flight and (
                abs(residual) < _QTY_EPS or abs(residual) * mark < self.min_trade_notional
            ):
                result.skipped.append(key)
                continue

            # In-flight AC children: drain next slice unless target flipped sign.
            trade_delta = self._next_trade_delta(key, residual, mark)
            if abs(trade_delta) < _QTY_EPS:
                result.skipped.append(key)
                continue

            # Protections: while locked, forbid opening/increasing exposure but
            # still allow reductions and exits (freqtrade's lock semantics).
            if locked and key in locked:
                reducing = target_qty == 0.0 or (
                    abs(target_qty) < abs(cur) and target_qty * cur >= 0
                )
                if not reducing:
                    result.locked.append(key)
                    continue

            side = OrderSide.BUY if trade_delta > 0 else OrderSide.SELL
            qty = abs(trade_delta)
            if side == OrderSide.BUY:
                # Sizing against EQUITY is right for a target weight; the order is paid for in
                # CASH, and the fill lands above the mark by the venue's slippage. So a
                # fully-invested book asks for exactly one slippage more than it holds on its
                # last leg, and the venue refuses the whole leg (qs-8zjb: 250 of 490 orders,
                # book left ~30% in cash with nothing reporting it).
                #
                # Trim to what is affordable rather than submit a doomed order: a leg short by
                # a rounding remainder is far closer to the requested weight than no leg at
                # all. `_CASH_HEADROOM` covers the slippage and fee charged after the fill;
                # sizing to the last cent guarantees the refusal it is meant to avoid.
                qty = _affordable_qty(qty, mark, self.router.for_symbol(sym), lot)
                if qty <= _QTY_EPS:
                    result.skipped.append(key)
                    continue
            if self.policy is not None:
                order = self.policy.plan_order(
                    client_id=decision_client_id(self._scope, tick_seq, key),
                    symbol=sym,
                    side=side,
                    qty=qty,
                    ref_price=mark,
                ).to_order()
            else:
                order = Order(
                    client_id=decision_client_id(self._scope, tick_seq, key),
                    symbol=sym,
                    side=side,
                    type=OrderType.MARKET,
                    qty=qty,
                )
            # TCA decision price = mark at reconcile decision, on BOTH the policy
            # and legacy paths (qs-lop three-price contract).
            order.decision_price = float(mark)
            check = self.risk.check(order, account, mark, now=now)
            if not check.ok:
                result.blocked.append((order, check.reason))
                continue
            filled = self.router.submit(order)
            result.submitted.append(filled)
            if filled.status == OrderStatus.REJECTED:
                # Measured on the first end-to-end dry run (qs-8zjb): a fully-invested book
                # sizes against equity while the fill lands at mark x (1 + slippage), so its
                # last order overdraws by exactly the slippage and the venue refuses. 250 of
                # 490 orders were rejected across one track and NOTHING reported it — the
                # book simply sat ~30% in cash, which in a falling market read as skill.
                result.rejected.append((filled, "venue rejected (insufficient cash or venue rule)"))
                continue
            self._charge_fill_cost(filled, sym, scenario=scenario, fee_bps=fee_bps)
            tca = _fill_tca(filled, scenario=scenario, now=now)
            if tca is not None:
                result.fills.append(tca)

        return result

    def _charge_fill_cost(
        self, order: Order, sym: Symbol, *, scenario: str, fee_bps: float | None
    ) -> None:
        """Debit the market's measured transaction cost from the fill's account —
        the broker boundary, so every consumer of ``tick`` inherits it (qs-6b3)."""
        if order.status != OrderStatus.FILLED or order.avg_fill_price is None:
            return
        filled_qty = order.filled_qty or order.qty
        notional = order.avg_fill_price * filled_qty
        if notional <= 0:
            return
        bps = _resolve_cost_bps(sym.market_full, scenario, fee_bps, notional)
        if bps <= 0:
            return
        fee = notional * bps / 1e4
        charge_fee = getattr(self.router.for_symbol(sym), "charge_fee", None)
        if callable(charge_fee):
            charge_fee(sym, fee)

    def _next_trade_delta(self, key: str, residual: float, mark: float) -> float:
        """Pick this tick's signed delta: next AC child, or (re)batch residual, or dump."""
        pending = self._pending.get(key)
        if pending is not None and pending.slices:
            nxt = pending.slices[0]
            # Target flipped vs scheduled direction → drop schedule, replan from residual.
            if abs(residual) > _QTY_EPS and nxt * residual < 0:
                self._pending.pop(key, None)
            else:
                child = pending.slices.pop(0)
                if not pending.slices:
                    self._pending.pop(key, None)
                return child

        if abs(residual) < _QTY_EPS:
            self._pending.pop(key, None)
            return 0.0

        return self._maybe_batch(key, residual, mark)

    def _maybe_batch(self, key: str, delta: float, mark: float) -> float:
        """Return this tick's (possibly sliced) signed delta; stash remaining children."""
        cfg = self.ac_batch
        if cfg is None or abs(delta) * mark < cfg.large_notional or cfg.n_periods <= 1:
            return delta

        sched = optimal_execution_trajectory(
            abs(delta),
            n_periods=cfg.n_periods,
            volatility=cfg.volatility,
            temporary_impact=cfg.temporary_impact,
            risk_aversion=cfg.risk_aversion,
            horizon=cfg.horizon,
        )
        sign = 1.0 if delta > 0 else -1.0
        signed = [sign * float(t) for t in sched.trades]
        # Pin last slice so float drift cannot break slice-sum = parent delta.
        signed[-1] = delta - sum(signed[:-1])
        first, rest = signed[0], signed[1:]
        if rest:
            self._pending[key] = _PendingChildren(slices=rest)
        else:
            self._pending.pop(key, None)
        return first


def _fill_tca(order: Order, *, scenario: str, now: datetime | None) -> FillTCA | None:
    """Build a FillTCA from a submitted order when the three prices are present."""
    if order.status != OrderStatus.FILLED:
        return None
    if order.avg_fill_price is None or order.decision_price is None:
        return None
    # Do NOT fall back to decision_price: that makes "delay unmeasured" identical to
    # "delay was zero", and the unobserved cost then lands in drift attribution's residual --
    # the bucket labelled alpha decay. A data gap must not read as a dead edge.
    arrival = order.arrival_price
    return FillTCA(
        market=order.symbol.market_full,
        symbol=str(order.symbol),
        side=order.side,
        qty=order.filled_qty or order.qty,
        decision_price=float(order.decision_price),
        arrival_price=float(arrival) if arrival is not None else None,
        fill_price=float(order.avg_fill_price),
        scenario=scenario,
        ts=now or order.created_at,
    )
