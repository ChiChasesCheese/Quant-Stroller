"""Resident live position / PnL keeper + realized↔expected reconcile (qs-lve.14).

The §2.5 / §2.6 row of ``docs/architecture/live-and-event-driven.md`` that this
closes: *"每 tick mark-to-market + 已/未实现拆分"* was ❌ and *"实时持仓"* was 🟡
(we only ever had the broker's own snapshot). This module keeps our OWN book —
folded incrementally from the fills the live path already produces — and then
**diffs it against the venue** on a resident cadence, writing every outcome to
the ledger and alerting past an explicit tolerance.

What this is NOT
----------------
* **Not a second OMS.** Orders still flow exclusively ``LiveEngine.tick`` →
  ``BrokerRouter`` → ``BaseBroker``. We only *observe* the fills that path
  produced (``TickResult.submitted`` / ``TradeDB``).
* **Not a second store.** Fills are persisted by ``quant.execution.trade_db``
  (qs-lve.5); reconcile outcomes are persisted through the existing ledger seam
  (``quant.experiment.ledger.record``) into their own root, so research verdicts
  and ops reconciles never share a table.
* **Not a rival of boot-reconcile.** ``quant.execution.boot_reconcile`` owns the
  ONE fail-closed startup gate (halt before the first order). This module is the
  *resident* check that runs after every tick and reports rather than halts —
  and it shares that gate's quantity tolerance by construction
  (``ReconcileTolerance.qty_abs is boot_reconcile._QTY_TOL``) so the two can
  never disagree about what "equal" means.
* **Not a feed.** Marks arrive through an injected ``marks_source``; ticket
  ``qs-lve.10``'s live L1 feed handler is the production supplier, and a
  backtest/paper caller can pass a plain dict. This module deliberately does not
  import the feed package.

The honesty bar
---------------
* **A missing mark is not a zero and a stale mark is not a mark.** A position we
  cannot mark is reported as ``unmarkable`` with a reason; its unrealized PnL is
  ``None``, never 0.0 and never "valued at cost" to make the table look whole.
  The book-level totals go ``None`` too — an incomplete book says so.
* **Mismatched currencies are never summed.** Every symbol's PnL lives in its
  own quote currency; aggregating to a reporting currency requires an injected
  FX rate. A missing rate is reported (``BookPnL.missing_fx``) and raisable
  (``raise_if_incomplete``) — never defaulted to 1.0.
* **Reconcile can say BREAK loudly.** The result is a typed
  :class:`ReconcileReport` with a break taxonomy (:class:`BreakKind`), not a
  bool, and *not* a check that can only pass.
* **A clean run is evidence, not silence.** Clean reconciles are written to the
  ledger too — that is precisely what ``qs-av1`` needs to close its
  reconcile→ledger loop.
* **Costs are not relaxed.** Fees fold into realized PnL through the SAME
  ``quant.core.cost_model.resolve_fee_bps`` seam the research gate, the backtest
  engine and ``LiveEngine`` use (qs-6b3) — mandatory by default, with an
  explicit ``fee_bps=`` override as the only (never silent) opt-out.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

import pandas as pd
from loguru import logger

from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderStatus, Position
from quant.execution.boot_reconcile import _QTY_TOL
from quant.execution.trade_db import FillRecord, TradeDB
from quant.notify import Level, Notification, NotificationManager, emit_notify

__all__ = [
    "DEFAULT_MARKET_CURRENCY",
    "DEFAULT_RECONCILE_LEDGER_ROOT",
    "BookPnL",
    "BreakKind",
    "CurrencyPnL",
    "IncompletePnLError",
    "LivePositionMonitor",
    "Mark",
    "MissingFxRateError",
    "PositionBreak",
    "PositionFill",
    "PositionKeeper",
    "PositionSource",
    "PositionState",
    "ReconcileReport",
    "ReconcileStatus",
    "ReconcileTolerance",
    "SymbolPnL",
    "fill_from_order",
    "fills_from_records",
    "load_reconcile_ledger",
    "quote_currency",
    "reconcile_notification",
    "record_reconcile",
]

# A position smaller than this in absolute qty is flat (float-noise floor). Same
# magnitude as boot_reconcile's tolerance so "flat" and "equal" agree.
_QTY_EPS = 1e-12


# --------------------------------------------------------------------------- errors


class UnknownCurrencyError(ValueError):
    """No quote currency could be resolved for a symbol.

    Deliberately an error rather than a USD default: silently booking a CNY or
    USDT position as USD is exactly the multi-currency accounting bug this module
    exists to prevent. Inject ``PositionKeeper(currency_of=...)`` for a market we
    do not know yet."""


class MissingFxRateError(LookupError):
    """A reporting-currency total was demanded while an FX rate was missing."""


class IncompletePnLError(RuntimeError):
    """A complete book was demanded while some position could not be marked."""


# ------------------------------------------------------------------------ currency

# Quote currency by ``Symbol.market_full``. Crypto pairs carry their quote in the
# code itself (``BTC/USDT``) and are parsed rather than tabled. Deliberately NOT
# read from ``config/markets/*.yaml``: those files have no currency key today, and
# inventing one is a sibling ticket's call — this map is the explicit, auditable
# stand-in, overridable per-keeper via ``currency_of``.
DEFAULT_MARKET_CURRENCY: dict[str, str] = {
    "us.stock": "USD",
    "cn.stock": "CNY",
    "onchain.eth": "USD",
    "polymarket.binary": "USD",
}


def quote_currency(symbol: Symbol) -> str:
    """The currency a position in ``symbol`` settles / is quoted in.

    Resolution order, each rule explicit and none of them a guess:

    1. a pair code (``BTC/USDT``, ``BTC/USDT:USDT``) → the text after ``/``
       (margin suffix after ``:`` stripped) — the venue itself states the quote;
    2. ``fx.spot`` six-letter codes (``EURUSD``) → the last three letters, the
       universal FX convention for base/quote;
    3. :data:`DEFAULT_MARKET_CURRENCY` by ``market_full``;
    4. otherwise raise :class:`UnknownCurrencyError` — never fall back to USD.
    """
    code = symbol.code
    if "/" in code:
        quote = code.split("/", 1)[1]
        return quote.split(":", 1)[0].upper()
    if symbol.market_full == "fx.spot" and len(code) == 6 and code.isalpha():
        return code[3:].upper()
    ccy = DEFAULT_MARKET_CURRENCY.get(symbol.market_full)
    if ccy is None:
        raise UnknownCurrencyError(
            f"no quote currency known for {symbol} (market {symbol.market_full!r}); "
            "pass PositionKeeper(currency_of=...) or extend DEFAULT_MARKET_CURRENCY"
        )
    return ccy


FxSource = Mapping[tuple[str, str], float] | Callable[[str, str], float | None] | None


def _fx_lookup(fx: FxSource, base: str, quote: str) -> float | None:
    """``base``→``quote`` rate, or ``None`` when unavailable.

    Identity (``base == quote``) is 1.0 by definition, not by default. Rates are
    looked up in the stated direction ONLY: silently inverting a configured
    ``USD/USDT`` into ``USDT/USD`` would hide a half-configured FX source, and a
    half-configured source is how mismatched currencies get summed."""
    if base == quote:
        return 1.0
    if fx is None:
        return None
    rate = fx(base, quote) if callable(fx) else fx.get((base, quote))
    if rate is None:
        return None
    rate = float(rate)
    return rate if rate > 0 else None


# ---------------------------------------------------------------------------- marks


@dataclass(frozen=True)
class Mark:
    """A price with (optionally) the time it was observed.

    ``ts`` is what makes staleness checkable. ``qs-lve.10``'s feed handler stamps
    it; a plain ``float`` mark is accepted for paper/backtest callers, but under a
    configured staleness budget an undated mark is *unverifiable*, not fresh."""

    price: float
    ts: datetime | None = None


MarksLike = Mapping[Symbol, "float | Mark"]
MarksSource = Callable[[], MarksLike] | MarksLike


def _resolve_marks(source: MarksSource) -> MarksLike:
    return source() if callable(source) else source


def _as_mark(value: float | Mark) -> Mark:
    return value if isinstance(value, Mark) else Mark(price=float(value))


# ----------------------------------------------------------------------- fill input


@dataclass(frozen=True)
class PositionFill:
    """One executed fill, normalized for folding.

    ``fill_id`` is the **idempotency key** — the venue order id when we have one,
    else the ``client_id`` (qs-lve.5's local idempotency key). Replaying a fill
    with an id already folded is a no-op, which is what makes crash recovery and
    duplicate venue messages safe."""

    fill_id: str
    symbol: Symbol
    side: OrderSide
    qty: float
    price: float
    fee: float = 0.0
    ts: datetime | None = None

    @property
    def signed_qty(self) -> float:
        return self.qty if self.side == OrderSide.BUY else -self.qty


def fill_from_order(order: Order, *, fee: float = 0.0) -> PositionFill | None:
    """Project a FILLED order into a :class:`PositionFill` (``None`` otherwise).

    ``fee`` is a parameter rather than a field read off the order because
    ``LiveEngine`` charges the market's measured cost at the *broker* boundary
    (``charge_fee``) and never stamps it on the ``Order`` — see
    :meth:`PositionKeeper.observe_orders`, which recomputes it from the same
    ``cost_model`` seam so realized PnL is net of the real cost, not of zero."""
    if order.status != OrderStatus.FILLED:
        return None
    if order.avg_fill_price is None:
        return None
    qty = order.filled_qty or order.qty
    if qty <= 0:
        return None
    key = order.id or order.client_id
    if not key:
        return None
    return PositionFill(
        fill_id=key,
        symbol=order.symbol,
        side=order.side,
        qty=float(qty),
        price=float(order.avg_fill_price),
        fee=float(fee),
        ts=order.created_at,
    )


def fills_from_records(records: Iterable[FillRecord]) -> list[PositionFill]:
    """Project persisted ``TradeDB`` fill rows into :class:`PositionFill`.

    Fees are 0.0 here: ``TradeDB`` journals price/qty, not the separately-charged
    cost. :meth:`PositionKeeper.sync_from_trade_db` re-derives them from the cost
    model so a cold start reproduces the same net realized PnL as the live path."""
    out: list[PositionFill] = []
    for r in records:
        ts = None
        if r.created_at:
            try:
                ts = datetime.fromisoformat(r.created_at)
            except ValueError:  # pragma: no cover - defensive, journal writes isoformat
                ts = None
        out.append(
            PositionFill(
                fill_id=r.fill_id,
                symbol=Symbol.parse(r.symbol),
                side=OrderSide(r.side),
                qty=float(r.qty),
                price=float(r.price),
                ts=ts,
            )
        )
    return out


# ------------------------------------------------------------------ position state


@dataclass
class PositionState:
    """Our running book for ONE symbol: signed qty, average cost, realized PnL.

    ``realized_pnl`` is **net of fees** (the §2.5 "费用/资金费折进 realized" row);
    ``fees`` keeps the drag visible and ``gross_realized_pnl`` recovers the
    pre-cost number, so nobody has to guess which convention a report used."""

    symbol: Symbol
    currency: str
    qty: float = 0.0
    avg_cost: float = 0.0
    realized_pnl: float = 0.0
    fees: float = 0.0
    n_fills: int = 0
    last_fill_ts: datetime | None = None

    @property
    def gross_realized_pnl(self) -> float:
        """Realized PnL before transaction costs."""
        return self.realized_pnl + self.fees

    @property
    def is_flat(self) -> bool:
        return abs(self.qty) <= _QTY_EPS

    def apply(self, fill: PositionFill) -> None:
        """Fold one fill in, average-cost convention.

        * same direction (or opening) → weighted-average cost;
        * partial close → realize on the closed quantity, average cost of the
          REMAINING leg is untouched;
        * sign flip → realize the whole old leg, then reopen the remainder at the
          fill price (the new leg has no memory of the old one's cost).
        """
        signed = fill.signed_qty
        old_qty, old_avg = self.qty, self.avg_cost

        if abs(old_qty) <= _QTY_EPS:
            self.qty = signed
            self.avg_cost = fill.price
        elif old_qty * signed > 0:  # increasing an existing leg
            new_qty = old_qty + signed
            self.avg_cost = (old_avg * old_qty + fill.price * signed) / new_qty
            self.qty = new_qty
        else:  # reducing, closing, or flipping
            closed = min(abs(signed), abs(old_qty))
            direction = 1.0 if old_qty > 0 else -1.0
            self.realized_pnl += (fill.price - old_avg) * closed * direction
            new_qty = old_qty + signed
            if abs(new_qty) <= _QTY_EPS:
                self.qty = 0.0
                self.avg_cost = 0.0
            elif new_qty * old_qty > 0:  # partial close
                self.qty = new_qty
            else:  # flipped past flat
                self.qty = new_qty
                self.avg_cost = fill.price

        self.fees += fill.fee
        self.realized_pnl -= fill.fee
        self.n_fills += 1
        if fill.ts is not None:
            self.last_fill_ts = fill.ts


# ------------------------------------------------------------------------- PnL view


@dataclass(frozen=True)
class SymbolPnL:
    """Mark-to-market of one symbol, in that symbol's own quote currency."""

    symbol: str
    currency: str
    qty: float
    avg_cost: float
    mark: float | None
    market_value: float | None
    realized_pnl: float
    gross_realized_pnl: float
    unrealized_pnl: float | None
    fees: float
    unmarkable_reason: str | None = None

    @property
    def markable(self) -> bool:
        return self.unmarkable_reason is None


@dataclass(frozen=True)
class CurrencyPnL:
    """The book's PnL sleeve for ONE quote currency — never mixed with another."""

    currency: str
    market_value: float | None
    realized_pnl: float
    unrealized_pnl: float | None
    fees: float
    fx_rate: float | None = None  # to the reporting currency; None = unavailable


@dataclass(frozen=True)
class BookPnL:
    """The whole book, marked, per symbol / per currency / aggregated.

    Reporting-currency totals are ``None`` whenever the book is not whole — an
    unmarkable position or a missing FX rate. That is the point: a number here is
    a promise that every leg behind it was actually valued."""

    ts: datetime
    reporting_currency: str
    by_symbol: tuple[SymbolPnL, ...] = ()
    by_currency: tuple[CurrencyPnL, ...] = ()
    market_value: float | None = None
    realized_pnl: float | None = None
    unrealized_pnl: float | None = None
    fees: float | None = None
    unmarkable: tuple[str, ...] = ()
    missing_fx: tuple[str, ...] = ()

    @property
    def complete(self) -> bool:
        """Every open position marked AND every currency convertible."""
        return not self.unmarkable and not self.missing_fx

    def raise_if_incomplete(self) -> None:
        """Fail loudly instead of consuming a half-book.

        Missing FX raises :class:`MissingFxRateError`; an unmarkable position
        raises :class:`IncompletePnLError`. Callers that would rather branch than
        raise read :attr:`complete` / :attr:`unmarkable` / :attr:`missing_fx`."""
        if self.missing_fx:
            raise MissingFxRateError(
                f"no FX rate to {self.reporting_currency} for {', '.join(self.missing_fx)}"
            )
        if self.unmarkable:
            raise IncompletePnLError(f"unmarkable positions: {', '.join(self.unmarkable)}")


# ------------------------------------------------------------------------- keeper


@dataclass
class PositionKeeper:
    """Resident book: folds fills into positions, marks them, splits the PnL.

    Idempotent by construction — ``apply`` is keyed on ``PositionFill.fill_id``,
    so replaying a journal after a crash, or re-observing the same ``TickResult``,
    changes nothing.

    ``scenario`` / ``fee_bps`` mirror ``LiveEngine.tick``'s contract exactly:
    ``fee_bps=None`` resolves the market's real measured cost, and an explicit
    value is the only (never silent) opt-out. Keep them equal to whatever the
    engine was ticked with, or realized PnL and the engine's cash will disagree.
    """

    currency_of: Callable[[Symbol], str] = field(default_factory=lambda: quote_currency)
    scenario: str = "central"
    fee_bps: float | None = None
    _states: dict[str, PositionState] = field(default_factory=dict, repr=False)
    _seen: set[str] = field(default_factory=set, repr=False)

    # ---- folding ----------------------------------------------------------

    def apply(self, fill: PositionFill) -> bool:
        """Fold one fill; ``False`` if ``fill_id`` was already folded (no-op)."""
        if fill.fill_id in self._seen:
            return False
        key = str(fill.symbol)
        state = self._states.get(key)
        if state is None:
            state = PositionState(symbol=fill.symbol, currency=self.currency_of(fill.symbol))
            self._states[key] = state
        state.apply(fill)
        self._seen.add(fill.fill_id)
        return True

    def apply_many(self, fills: Iterable[PositionFill]) -> int:
        """Fold many fills; returns how many were NEW."""
        return sum(1 for f in fills if self.apply(f))

    def observe_orders(self, orders: Iterable[Order], *, charge_fees: bool = True) -> int:
        """Fold the FILLED orders of a tick (``TickResult.submitted``).

        ``charge_fees`` recomputes each fill's cost from the same
        ``cost_model.resolve_fee_bps`` seam ``LiveEngine`` charged it with, since
        the engine debits the broker's cash and leaves nothing on the ``Order``.
        Setting it False is the hermetic frictionless-mechanics escape hatch —
        never a production default."""
        n = 0
        for order in orders:
            probe = fill_from_order(order)
            if probe is None:
                continue
            fee = self._fee_for(probe) if charge_fees else 0.0
            if self.apply(
                PositionFill(
                    fill_id=probe.fill_id,
                    symbol=probe.symbol,
                    side=probe.side,
                    qty=probe.qty,
                    price=probe.price,
                    fee=fee,
                    ts=probe.ts,
                )
            ):
                n += 1
        return n

    def sync_from_trade_db(self, db: TradeDB, *, charge_fees: bool = True) -> int:
        """Replay the durable fill journal (qs-lve.5) — returns how many were NEW.

        This is the crash-recovery path: a fresh process rebuilds the whole book
        from ``TradeDB`` and a warm process can call it repeatedly for free."""
        n = 0
        for fill in fills_from_records(db.fills()):
            fee = self._fee_for(fill) if charge_fees else 0.0
            if self.apply(
                PositionFill(
                    fill_id=fill.fill_id,
                    symbol=fill.symbol,
                    side=fill.side,
                    qty=fill.qty,
                    price=fill.price,
                    fee=fee,
                    ts=fill.ts,
                )
            ):
                n += 1
        return n

    def _fee_for(self, fill: PositionFill) -> float:
        """The market's measured one-way cost for this fill, in quote currency."""
        notional = fill.price * fill.qty
        if notional <= 0:
            return 0.0
        try:
            from quant.core.cost_model import resolve_fee_bps

            bps = float(
                resolve_fee_bps(
                    self.fee_bps,
                    market=fill.symbol.market_full,
                    scenario=self.scenario,
                    notional=notional,
                )
            )
        except Exception:
            logger.warning(
                "qs-lve.14: no cost config for market {!r} — zero fee folded into realized PnL",
                fill.symbol.market_full,
            )
            return 0.0
        return notional * bps / 1e4 if bps > 0 else 0.0

    # ---- projection -------------------------------------------------------

    def state(self, symbol: Symbol) -> PositionState | None:
        return self._states.get(str(symbol))

    def states(self) -> list[PositionState]:
        """Every symbol we have ever folded a fill for, flat ones included
        (they still carry realized PnL), sorted by symbol for stable replay."""
        return [self._states[k] for k in sorted(self._states)]

    def positions(self) -> list[Position]:
        """Open positions as core :class:`~quant.core.types.Position` rows.

        ``market_price`` is left ``None`` on purpose — this projection is our
        *cost* book; marking is :meth:`mark_to_market`'s job and needs a marks
        source it can judge for freshness."""
        return [
            Position(symbol=s.symbol, qty=s.qty, avg_price=s.avg_cost, market_price=None)
            for s in self.states()
            if not s.is_flat
        ]

    # ---- mark-to-market ---------------------------------------------------

    def mark_to_market(
        self,
        marks: MarksLike,
        *,
        now: datetime | None = None,
        reporting_currency: str = "USD",
        fx: FxSource = None,
        max_staleness_sec: float | None = None,
    ) -> BookPnL:
        """Value the book. Unmarkable positions are reported, never invented.

        ``max_staleness_sec`` turns freshness into a checkable property: a mark
        older than the budget is ``stale_mark`` and an *undated* mark is
        ``undated_mark`` — under a budget we refuse to assume freshness we cannot
        prove. Without a budget, undated marks are accepted (the paper/backtest
        contract, where marks are the tick's own prices).

        Aggregation to ``reporting_currency`` goes through ``fx``; a currency
        without a rate lands in :attr:`BookPnL.missing_fx` and the reporting-
        currency totals become ``None``. Note the honest approximation: realized
        PnL accrued over time is converted at TODAY's rate, so a multi-currency
        realized total is a snapshot valuation, not a historical-rate ledger.
        """
        ts = now or datetime.now(tz=UTC)
        rows: list[SymbolPnL] = []
        unmarkable: list[str] = []

        for state in self.states():
            mark, reason = self._judge_mark(
                marks, state.symbol, ts=ts, max_staleness_sec=max_staleness_sec
            )
            if state.is_flat:
                # Nothing to value: a flat symbol needs no mark, and its realized
                # history is fully known. Never counted as unmarkable.
                rows.append(
                    SymbolPnL(
                        symbol=str(state.symbol),
                        currency=state.currency,
                        qty=0.0,
                        avg_cost=0.0,
                        mark=mark,
                        market_value=0.0,
                        realized_pnl=state.realized_pnl,
                        gross_realized_pnl=state.gross_realized_pnl,
                        unrealized_pnl=0.0,
                        fees=state.fees,
                    )
                )
                continue
            if mark is None:
                unmarkable.append(str(state.symbol))
                rows.append(
                    SymbolPnL(
                        symbol=str(state.symbol),
                        currency=state.currency,
                        qty=state.qty,
                        avg_cost=state.avg_cost,
                        mark=None,
                        market_value=None,
                        realized_pnl=state.realized_pnl,
                        gross_realized_pnl=state.gross_realized_pnl,
                        unrealized_pnl=None,
                        fees=state.fees,
                        unmarkable_reason=reason,
                    )
                )
                continue
            rows.append(
                SymbolPnL(
                    symbol=str(state.symbol),
                    currency=state.currency,
                    qty=state.qty,
                    avg_cost=state.avg_cost,
                    mark=mark,
                    market_value=state.qty * mark,
                    realized_pnl=state.realized_pnl,
                    gross_realized_pnl=state.gross_realized_pnl,
                    unrealized_pnl=(mark - state.avg_cost) * state.qty,
                    fees=state.fees,
                )
            )

        return _aggregate(
            rows,
            ts=ts,
            reporting_currency=reporting_currency,
            fx=fx,
            unmarkable=tuple(unmarkable),
        )

    @staticmethod
    def _judge_mark(
        marks: MarksLike,
        symbol: Symbol,
        *,
        ts: datetime,
        max_staleness_sec: float | None,
    ) -> tuple[float | None, str | None]:
        raw = marks.get(symbol)
        if raw is None:
            return None, "missing_mark"
        mark = _as_mark(raw)
        if not mark.price > 0:
            return None, "bad_mark"
        if max_staleness_sec is None:
            return mark.price, None
        if mark.ts is None:
            return None, "undated_mark"
        stamped = mark.ts if mark.ts.tzinfo is not None else mark.ts.replace(tzinfo=UTC)
        age = (ts - stamped).total_seconds()
        if age > max_staleness_sec:
            return None, "stale_mark"
        return mark.price, None


def _aggregate(
    rows: Sequence[SymbolPnL],
    *,
    ts: datetime,
    reporting_currency: str,
    fx: FxSource,
    unmarkable: tuple[str, ...],
) -> BookPnL:
    """Group per currency, then convert — never sum across currencies first."""
    per_ccy: dict[str, list[SymbolPnL]] = {}
    for row in rows:
        per_ccy.setdefault(row.currency, []).append(row)

    sleeves: list[CurrencyPnL] = []
    missing_fx: list[str] = []
    for ccy in sorted(per_ccy):
        legs = per_ccy[ccy]
        mv: float | None = 0.0
        up: float | None = 0.0
        for leg in legs:
            if leg.market_value is None or leg.unrealized_pnl is None:
                mv = None
                up = None
                break
            mv = (mv or 0.0) + leg.market_value
            up = (up or 0.0) + leg.unrealized_pnl
        rate = _fx_lookup(fx, ccy, reporting_currency)
        if rate is None:
            missing_fx.append(ccy)
        sleeves.append(
            CurrencyPnL(
                currency=ccy,
                market_value=mv,
                realized_pnl=sum(leg.realized_pnl for leg in legs),
                unrealized_pnl=up,
                fees=sum(leg.fees for leg in legs),
                fx_rate=rate,
            )
        )

    total_mv: float | None = 0.0
    total_realized: float | None = 0.0
    total_unrealized: float | None = 0.0
    total_fees: float | None = 0.0
    for sleeve in sleeves:
        rate = sleeve.fx_rate
        if rate is None:
            total_mv = total_realized = total_unrealized = total_fees = None
            break
        total_realized = (total_realized or 0.0) + sleeve.realized_pnl * rate
        total_fees = (total_fees or 0.0) + sleeve.fees * rate
        if sleeve.market_value is None or sleeve.unrealized_pnl is None:
            total_mv = None
            total_unrealized = None
        else:
            if total_mv is not None:
                total_mv += sleeve.market_value * rate
            if total_unrealized is not None:
                total_unrealized += sleeve.unrealized_pnl * rate

    return BookPnL(
        ts=ts,
        reporting_currency=reporting_currency,
        by_symbol=tuple(rows),
        by_currency=tuple(sleeves),
        market_value=total_mv,
        realized_pnl=total_realized,
        unrealized_pnl=total_unrealized,
        fees=total_fees,
        unmarkable=unmarkable,
        missing_fx=tuple(missing_fx),
    )


# ---------------------------------------------------------------- break taxonomy


class BreakKind(StrEnum):
    """How our book and the venue disagree. One kind per *cause*, because
    "positions don't match" and "we can't value what we hold" need different
    human responses."""

    QUANTITY = "quantity"
    """Same symbol on both sides, different size — a missed/duplicated fill."""

    PRICE = "price"
    """Same size, different average cost — a fee/price-convention or partial-fill
    accounting disagreement. Silent money, so it is a break, not a note."""

    UNKNOWN_POSITION = "unknown_position"
    """Present on exactly one side: the venue holds something we never traded
    (orphan / manual intervention / external fill), or we think we hold something
    the venue does not."""

    PNL = "pnl"
    """The venue's reported equity disagrees with our marked book beyond
    tolerance — the aggregate cross-check that catches what per-symbol diffs miss."""

    UNMARKABLE = "unmarkable"
    """We hold something we cannot honestly value (missing / stale mark). Not a
    reconciliation *pass* with a footnote — the book is not verified."""

    MISSING_FX = "missing_fx"
    """A currency sleeve has no rate to the reporting currency, so no book-level
    number exists to reconcile."""


class ReconcileStatus(StrEnum):
    CLEAN = "clean"
    BREAK = "break"


@dataclass(frozen=True)
class PositionBreak:
    """One typed disagreement. ``delta = realized - expected`` reads the same
    direction as ``boot_reconcile.PositionMismatch`` (venue minus local)."""

    kind: BreakKind
    symbol: str
    expected: float | None
    realized: float | None
    tolerance: float
    detail: str = ""

    @property
    def delta(self) -> float | None:
        if self.expected is None or self.realized is None:
            return None
        return self.realized - self.expected

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind.value,
            "symbol": self.symbol,
            "expected": self.expected,
            "realized": self.realized,
            "delta": self.delta,
            "tolerance": self.tolerance,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class ReconcileTolerance:
    """How much disagreement is noise. **Explicit config, not magic numbers.**

    Defaults and why:

    * ``qty_abs = 1e-6`` — identical to ``boot_reconcile._QTY_TOL`` by
      construction, so the resident check and the boot gate can never disagree
      about what "equal" means. Absorbs float noise, not a 1-unit mismatch.
    * ``qty_rel = 0.0`` — quantities are exact things (shares/lots/coins); a
      relative band would quietly forgive big books. Opt in per desk if needed.
    * ``price_bps = 25.0`` — a quarter of a percent on average cost. Wide enough
      for fee-convention and partial-fill rounding skew between us and a venue,
      narrow enough that a real mispricing (a wrong fill price, a missed
      corporate action) still trips it.
    * ``equity_abs = 1.0`` / ``equity_rel = 1e-3`` — an equity break must clear
      BOTH one unit of the reporting currency and 10 bps of the book, so tiny
      books do not alert on rounding and large books are not allowed to hide a
      material gap inside a percentage.
    * the three ``*_is_break`` flags default **True**: an orphan position, an
      unmarkable holding and a missing FX rate are failures of verification.
      Downgrading them is a deliberate, visible operator decision — and even
      downgraded, the underlying fact stays recorded in the report and ledger.
    """

    qty_abs: float = _QTY_TOL
    qty_rel: float = 0.0
    price_bps: float = 25.0
    equity_abs: float = 1.0
    equity_rel: float = 1e-3
    unknown_position_is_break: bool = True
    unmarkable_is_break: bool = True
    missing_fx_is_break: bool = True
    equity_is_break: bool = True

    def qty_threshold(self, expected: float, realized: float) -> float:
        return max(self.qty_abs, self.qty_rel * max(abs(expected), abs(realized)))

    def equity_threshold(self, expected: float) -> float:
        return max(self.equity_abs, self.equity_rel * abs(expected))

    def as_dict(self) -> dict[str, Any]:
        return {
            "qty_abs": self.qty_abs,
            "qty_rel": self.qty_rel,
            "price_bps": self.price_bps,
            "equity_abs": self.equity_abs,
            "equity_rel": self.equity_rel,
            "unknown_position_is_break": self.unknown_position_is_break,
            "unmarkable_is_break": self.unmarkable_is_break,
            "missing_fx_is_break": self.missing_fx_is_break,
            "equity_is_break": self.equity_is_break,
        }


@dataclass(frozen=True)
class ReconcileReport:
    """The typed outcome of one resident reconcile — never a bool."""

    ts: datetime
    book: str
    status: ReconcileStatus
    pnl: BookPnL
    breaks: tuple[PositionBreak, ...] = ()
    broker_equity: float | None = None
    expected_equity: float | None = None
    equity_checked: bool = False
    tolerance: ReconcileTolerance = field(default_factory=ReconcileTolerance)
    run_id: str = ""
    ledger_path: Path | None = None

    @property
    def break_kinds(self) -> tuple[str, ...]:
        seen: list[str] = []
        for b in self.breaks:
            if b.kind.value not in seen:
                seen.append(b.kind.value)
        return tuple(seen)

    @property
    def equity_delta(self) -> float | None:
        if self.broker_equity is None or self.expected_equity is None:
            return None
        return self.broker_equity - self.expected_equity

    def summary(self) -> str:
        head = self.status.value.upper()
        if self.status is ReconcileStatus.CLEAN:
            return (
                f"{head} — {self.book}: {len(self.pnl.by_symbol)} symbols reconciled, "
                f"equity {'checked' if self.equity_checked else 'not checked'}"
            )
        return f"{head} — {self.book}: {len(self.breaks)} break(s) [{', '.join(self.break_kinds)}]"

    def as_row(self) -> dict[str, Any]:
        """Flatten to one ledger row. Numeric holes are NaN (not None) so the
        parquet schema stays stable across clean and broken runs."""

        def _num(x: float | None) -> float:
            return float("nan") if x is None else float(x)

        return {
            "exp_id": self.run_id,
            "kind": "live_reconcile",
            "book": self.book,
            "ts": self.ts.isoformat(),
            "status": self.status.value,
            "n_breaks": len(self.breaks),
            "break_kinds": ",".join(self.break_kinds),
            "breaks_json": json.dumps([b.as_dict() for b in self.breaks], default=str),
            "reporting_currency": self.pnl.reporting_currency,
            "n_positions": sum(1 for s in self.pnl.by_symbol if s.qty != 0.0),
            "market_value": _num(self.pnl.market_value),
            "realized_pnl": _num(self.pnl.realized_pnl),
            "unrealized_pnl": _num(self.pnl.unrealized_pnl),
            "fees": _num(self.pnl.fees),
            "broker_equity": _num(self.broker_equity),
            "expected_equity": _num(self.expected_equity),
            "equity_delta": _num(self.equity_delta),
            "equity_checked": self.equity_checked,
            "complete": self.pnl.complete,
            "unmarkable": ",".join(self.pnl.unmarkable),
            "missing_fx": ",".join(self.pnl.missing_fx),
            "tolerance_json": json.dumps(self.tolerance.as_dict()),
        }


# ------------------------------------------------------------------- ledger + notify

DEFAULT_RECONCILE_LEDGER_ROOT = Path("research/ops/reconcile_ledger")
"""Own root, beside the research ledger — ops reconciles and research verdicts
never share a table (ADR-0004: the ledger is the numbers, bd is the status)."""


def record_reconcile(report: ReconcileReport, *, root: Path | str) -> Path:
    """Append one reconcile outcome to the ledger — clean runs included.

    Reuses ``quant.experiment.ledger.record`` (one atomic parquet per id) rather
    than starting a second store; idempotent on ``report.run_id``, so a daily
    ``run_id`` makes the daily patrol re-runnable."""
    from quant.experiment.ledger import record

    return record(report.as_row(), root=Path(root))


def load_reconcile_ledger(root: Path | str) -> pd.DataFrame:
    """Every recorded reconcile under ``root``, oldest first (empty if none)."""
    from quant.experiment.ledger import load_ledger

    df = load_ledger(Path(root))
    if df.empty:
        return df
    return df.sort_values(["ts", "exp_id"], kind="stable").reset_index(drop=True)


def reconcile_notification(report: ReconcileReport) -> Notification:
    """Map a :class:`ReconcileReport` onto the existing ``quant.notify`` seam."""
    return Notification(
        kind="live_reconcile",
        title=f"{report.status.value.upper()} — {report.book}",
        body=report.summary(),
        level=Level.ERROR if report.status is ReconcileStatus.BREAK else Level.INFO,
        data={
            "book": report.book,
            "ts": report.ts.isoformat(),
            "status": report.status.value,
            "n_breaks": len(report.breaks),
            "break_kinds": ",".join(report.break_kinds),
            "breaks": [b.as_dict() for b in report.breaks],
            "broker_equity": report.broker_equity,
            "expected_equity": report.expected_equity,
            "equity_delta": report.equity_delta,
            "unmarkable": list(report.pnl.unmarkable),
            "missing_fx": list(report.pnl.missing_fx),
            "run_id": report.run_id,
        },
    )


# ----------------------------------------------------------------- resident monitor


@runtime_checkable
class PositionSource(Protocol):
    """The venue side of the diff. Satisfied by :class:`~quant.broker.base.BaseBroker`
    and by :class:`~quant.execution.router.BrokerRouter` (multi-venue) alike."""

    def positions(self) -> list[Position]: ...

    def account(self) -> Account: ...


@dataclass
class LivePositionMonitor:
    """Resident keeper + mark-to-market + realized↔expected reconcile → ledger/notify.

    Wiring (nothing here submits an order)::

        result  = heartbeat.run_once(marks, weights)   # LiveEngine tick, real fills
        monitor.observe(result)                        # fold the fills we just made
        report  = monitor.reconcile()                  # diff vs the venue -> ledger

    ``marks_source`` is a callable (or mapping) of marks — ``qs-lve.10``'s live
    feed handler is the production supplier; a paper caller passes the tick's own
    dict. ``fx_source`` converts currency sleeves to ``reporting_currency``;
    without it, a multi-currency book simply has no book-level total (by design).

    ``reconcile`` writes to the ledger on EVERY run when ``ledger_root`` is set —
    a clean run is the evidence that the check ran. It notifies only past
    ``tolerance`` (``notify_clean=True`` opts into heartbeat-style INFO events)."""

    broker: PositionSource
    marks_source: MarksSource
    keeper: PositionKeeper = field(default_factory=PositionKeeper)
    fx_source: FxSource = None
    reporting_currency: str = "USD"
    tolerance: ReconcileTolerance = field(default_factory=ReconcileTolerance)
    ledger_root: Path | str | None = None
    notifier: NotificationManager | None = None
    notify_clean: bool = False
    max_staleness_sec: float | None = None
    book: str = "live"
    _seq: int = field(default=0, repr=False)

    # ---- ingest -----------------------------------------------------------

    def observe(self, result: Any, *, charge_fees: bool = True) -> int:
        """Fold a ``TickResult``'s submitted orders. Returns how many were NEW."""
        return self.keeper.observe_orders(result.submitted, charge_fees=charge_fees)

    def observe_orders(self, orders: Iterable[Order], *, charge_fees: bool = True) -> int:
        return self.keeper.observe_orders(orders, charge_fees=charge_fees)

    def observe_trade_db(self, db: TradeDB, *, charge_fees: bool = True) -> int:
        """Replay the durable journal (cold start / crash recovery). Idempotent."""
        return self.keeper.sync_from_trade_db(db, charge_fees=charge_fees)

    # ---- report -----------------------------------------------------------

    def snapshot(self, now: datetime | None = None) -> BookPnL:
        """Mark the book right now, without touching the venue."""
        return self.keeper.mark_to_market(
            _resolve_marks(self.marks_source),
            now=now,
            reporting_currency=self.reporting_currency,
            fx=self.fx_source,
            max_staleness_sec=self.max_staleness_sec,
        )

    def reconcile(
        self, now: datetime | None = None, *, run_id: str | None = None
    ) -> ReconcileReport:
        """Diff our book against the venue, then persist and (if broken) alert.

        Expected equity = the venue's reported **cash** plus OUR marked market
        value. Cash comes from the broker on purpose: we do not run a shadow cash
        ledger (that would be the second OMS this module refuses to be), so this
        check is a cross-check of *positions x marks*, not of cash. It is skipped
        — and reported as ``equity_checked=False``, never as a pass — whenever the
        book has no honest market value (unmarkable leg or missing FX)."""
        ts = now or datetime.now(tz=UTC)
        pnl = self.snapshot(now=ts)
        breaks: list[PositionBreak] = []

        venue_positions = {str(p.symbol): p for p in self.broker.positions()}
        ours = {str(s.symbol): s for s in self.keeper.states() if not s.is_flat}

        for key in sorted(venue_positions.keys() | ours.keys()):
            mine = ours.get(key)
            theirs = venue_positions.get(key)
            expected_qty = mine.qty if mine is not None else 0.0
            realized_qty = theirs.qty if theirs is not None else 0.0
            if mine is None or theirs is None:
                if self.tolerance.unknown_position_is_break:
                    side = "venue-only (orphan/external fill)" if mine is None else "internal-only"
                    breaks.append(
                        PositionBreak(
                            kind=BreakKind.UNKNOWN_POSITION,
                            symbol=key,
                            expected=expected_qty,
                            realized=realized_qty,
                            tolerance=0.0,
                            detail=side,
                        )
                    )
                continue
            qty_tol = self.tolerance.qty_threshold(expected_qty, realized_qty)
            if abs(realized_qty - expected_qty) > qty_tol:
                breaks.append(
                    PositionBreak(
                        kind=BreakKind.QUANTITY,
                        symbol=key,
                        expected=expected_qty,
                        realized=realized_qty,
                        tolerance=qty_tol,
                        detail="position size disagrees with the venue",
                    )
                )
            price_break = _avg_cost_break(key, mine.avg_cost, theirs.avg_price, self.tolerance)
            if price_break is not None:
                breaks.append(price_break)

        if self.tolerance.unmarkable_is_break:
            for sym in pnl.unmarkable:
                row = next((s for s in pnl.by_symbol if s.symbol == sym), None)
                breaks.append(
                    PositionBreak(
                        kind=BreakKind.UNMARKABLE,
                        symbol=sym,
                        expected=None,
                        realized=None,
                        tolerance=0.0,
                        detail=(row.unmarkable_reason if row is not None else None) or "unmarkable",
                    )
                )
        if self.tolerance.missing_fx_is_break:
            for ccy in pnl.missing_fx:
                breaks.append(
                    PositionBreak(
                        kind=BreakKind.MISSING_FX,
                        symbol=ccy,
                        expected=None,
                        realized=None,
                        tolerance=0.0,
                        detail=f"no {ccy}->{self.reporting_currency} rate; book total withheld",
                    )
                )

        account = self.broker.account()
        broker_equity = float(account.equity)
        expected_equity: float | None = None
        equity_checked = False
        if pnl.market_value is not None:
            expected_equity = float(account.cash) + pnl.market_value
            equity_checked = True
            eq_tol = self.tolerance.equity_threshold(expected_equity)
            if abs(broker_equity - expected_equity) > eq_tol and self.tolerance.equity_is_break:
                breaks.append(
                    PositionBreak(
                        kind=BreakKind.PNL,
                        symbol="<book>",
                        expected=expected_equity,
                        realized=broker_equity,
                        tolerance=eq_tol,
                        detail="venue equity disagrees with cash + our marked market value",
                    )
                )

        self._seq += 1
        rid = run_id or f"{self.book}-{ts.strftime('%Y%m%dT%H%M%S%f')}-{self._seq:04d}"
        report = ReconcileReport(
            ts=ts,
            book=self.book,
            status=ReconcileStatus.BREAK if breaks else ReconcileStatus.CLEAN,
            pnl=pnl,
            breaks=tuple(breaks),
            broker_equity=broker_equity,
            expected_equity=expected_equity,
            equity_checked=equity_checked,
            tolerance=self.tolerance,
            run_id=rid,
        )

        ledger_path: Path | None = None
        if self.ledger_root is not None:
            ledger_path = record_reconcile(report, root=self.ledger_root)
            report = ReconcileReport(**{**report.__dict__, "ledger_path": ledger_path})

        if report.status is ReconcileStatus.BREAK:
            logger.error("qs-lve.14 reconcile {}", report.summary())
            emit_notify(self.notifier, reconcile_notification(report))
        else:
            logger.info("qs-lve.14 reconcile {}", report.summary())
            if self.notify_clean:
                emit_notify(self.notifier, reconcile_notification(report))
        return report


def _avg_cost_break(
    symbol: str, expected: float, realized: float, tol: ReconcileTolerance
) -> PositionBreak | None:
    """Average-cost disagreement in bps of our own cost basis."""
    base = abs(expected)
    if base <= _QTY_EPS:
        return None
    drift_bps = abs(realized - expected) / base * 1e4
    if drift_bps <= tol.price_bps:
        return None
    return PositionBreak(
        kind=BreakKind.PRICE,
        symbol=symbol,
        expected=expected,
        realized=realized,
        tolerance=tol.price_bps,
        detail=f"average cost drift {drift_bps:.1f} bps > {tol.price_bps:.1f} bps",
    )
