"""Resident position/PnL keeper + realized↔expected reconcile (qs-lve.14).

Tests-as-spec for ``quant.execution.positions``. The honesty bar this file
encodes, gate by gate:

* fills fold into average cost incrementally — partial closes keep the average,
  a sign flip realizes the old leg and reopens the remainder at the fill price;
* replaying a fill (crash restart, duplicate venue message) must NOT double
  count — ``qs-lve.5``'s client-id / venue-id idempotency is the dedup key;
* **a missing mark is not a zero and a stale mark is not a mark** — an
  unmarkable position is REPORTED as unmarkable, never marked at cost so the
  PnL table looks complete;
* mismatched quote currencies are never silently summed; a missing FX rate is
  reported (and raisable), never defaulted to 1.0;
* reconcile classifies breaks into a typed taxonomy and can say BREAK loudly;
* every reconcile — clean runs included — lands in the ledger, so the ABSENCE of
  a break is evidence rather than silence (this is what unblocks ``qs-av1``);
* notify fires only past the explicitly configured tolerance.

Hermetic: a fake broker supplies the venue side, a real on-disk ``TradeDB``
supplies persisted fills, ledger writes go to ``tmp_path``. Zero network.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from quant.broker.base import BaseBroker
from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderStatus, OrderType, Position
from quant.execution.positions import (
    BreakKind,
    IncompletePnLError,
    LivePositionMonitor,
    Mark,
    MissingFxRateError,
    PositionFill,
    PositionKeeper,
    ReconcileStatus,
    ReconcileTolerance,
    UnknownCurrencyError,
    fill_from_order,
    load_reconcile_ledger,
    quote_currency,
    reconcile_notification,
)
from quant.execution.trade_db import TradeDB
from quant.notify import Level, Notification, NotificationManager

AAPL = Symbol.parse("us.stock.AAPL")
MSFT = Symbol.parse("us.stock.MSFT")
BTC = Symbol.parse("crypto.spot.BTC/USDT")
CN1 = Symbol.parse("cn.stock.600519")

T0 = datetime(2026, 7, 26, 12, 0, tzinfo=UTC)


# --------------------------------------------------------------------------- helpers


def _fill(
    fill_id: str,
    symbol: Symbol = AAPL,
    side: OrderSide = OrderSide.BUY,
    qty: float = 100.0,
    price: float = 10.0,
    fee: float = 0.0,
    ts: datetime | None = None,
) -> PositionFill:
    return PositionFill(
        fill_id=fill_id, symbol=symbol, side=side, qty=qty, price=price, fee=fee, ts=ts or T0
    )


class RecordingSink:
    """Captures notifications so tests can assert on fire / no-fire."""

    def __init__(self) -> None:
        self.events: list[Notification] = []

    def send(self, event: Notification) -> None:
        self.events.append(event)


class FakeBroker(BaseBroker):
    """A venue whose positions/account snapshot is whatever the test wires in."""

    supported_markets = ("us.stock", "crypto.spot", "cn.stock")

    def __init__(
        self,
        *,
        positions: list[Position] | None = None,
        cash: float = 0.0,
        equity: float | None = None,
    ) -> None:
        self._positions = positions or []
        self._cash = cash
        self._equity = equity

    def submit(self, order: Order) -> Order:  # pragma: no cover - not exercised
        return order

    def cancel(self, order_id: str) -> None:  # pragma: no cover - not exercised
        pass

    def positions(self) -> list[Position]:
        return list(self._positions)

    def account(self) -> Account:
        equity = self._equity
        if equity is None:
            equity = self._cash + sum((p.market_value or 0.0) for p in self._positions)
        return Account(cash=self._cash, equity=equity, positions=self.positions())


def _monitor(
    broker: BaseBroker,
    marks: dict[Symbol, float | Mark],
    *,
    tolerance: ReconcileTolerance | None = None,
    fx: dict[tuple[str, str], float] | None = None,
    ledger_root: Path | None = None,
    sink: RecordingSink | None = None,
    max_staleness_sec: float | None = None,
) -> LivePositionMonitor:
    return LivePositionMonitor(
        broker=broker,
        marks_source=lambda: marks,
        fx_source=fx,
        tolerance=tolerance or ReconcileTolerance(),
        ledger_root=ledger_root,
        notifier=None if sink is None else NotificationManager([sink]),
        max_staleness_sec=max_staleness_sec,
        book="unit",
    )


# ----------------------------------------------------------------- currency resolution


def test_quote_currency_from_market_and_pair() -> None:
    assert quote_currency(AAPL) == "USD"
    assert quote_currency(BTC) == "USDT"
    assert quote_currency(CN1) == "CNY"


def test_quote_currency_unknown_market_raises_rather_than_assuming_usd() -> None:
    with pytest.raises(UnknownCurrencyError):
        quote_currency(Symbol.parse("mars.stock.XYZ"))


# ------------------------------------------------------------------- fill folding


def test_single_buy_sets_qty_and_average_cost() -> None:
    keeper = PositionKeeper()
    keeper.apply(_fill("f1", qty=100.0, price=10.0))

    state = keeper.state(AAPL)
    assert state is not None
    assert state.qty == 100.0
    assert state.avg_cost == 10.0
    assert state.realized_pnl == 0.0


def test_two_buys_average_cost_incrementally() -> None:
    keeper = PositionKeeper()
    keeper.apply(_fill("f1", qty=100.0, price=10.0))
    keeper.apply(_fill("f2", qty=100.0, price=12.0))

    state = keeper.state(AAPL)
    assert state is not None
    assert state.qty == 200.0
    assert state.avg_cost == pytest.approx(11.0)


def test_partial_close_realizes_proportional_pnl_and_keeps_average() -> None:
    keeper = PositionKeeper()
    keeper.apply(_fill("f1", qty=100.0, price=10.0))
    keeper.apply(_fill("f2", side=OrderSide.SELL, qty=40.0, price=15.0))

    state = keeper.state(AAPL)
    assert state is not None
    assert state.qty == 60.0
    # average cost of the REMAINING leg is untouched by a partial close
    assert state.avg_cost == pytest.approx(10.0)
    assert state.realized_pnl == pytest.approx(40.0 * (15.0 - 10.0))


def test_full_close_flattens_and_realizes_everything() -> None:
    keeper = PositionKeeper()
    keeper.apply(_fill("f1", qty=100.0, price=10.0))
    keeper.apply(_fill("f2", side=OrderSide.SELL, qty=100.0, price=9.0))

    state = keeper.state(AAPL)
    assert state is not None
    assert state.qty == 0.0
    assert state.avg_cost == 0.0
    assert state.realized_pnl == pytest.approx(-100.0)
    # a flat symbol drops out of the projected positions
    assert keeper.positions() == []


def test_sign_flip_realizes_old_leg_then_reopens_remainder_at_fill_price() -> None:
    keeper = PositionKeeper()
    keeper.apply(_fill("f1", qty=100.0, price=10.0))
    # sell 160 @ 12 -> close the 100 long (+200 realized), open 60 short @ 12
    keeper.apply(_fill("f2", side=OrderSide.SELL, qty=160.0, price=12.0))

    state = keeper.state(AAPL)
    assert state is not None
    assert state.qty == pytest.approx(-60.0)
    assert state.avg_cost == pytest.approx(12.0)
    assert state.realized_pnl == pytest.approx(100.0 * (12.0 - 10.0))


def test_short_then_cover_realizes_gain_when_price_falls() -> None:
    keeper = PositionKeeper()
    keeper.apply(_fill("f1", side=OrderSide.SELL, qty=50.0, price=20.0))
    keeper.apply(_fill("f2", side=OrderSide.BUY, qty=50.0, price=18.0))

    state = keeper.state(AAPL)
    assert state is not None
    assert state.qty == 0.0
    assert state.realized_pnl == pytest.approx(50.0 * (20.0 - 18.0))


def test_short_position_unrealized_is_negative_when_price_rises() -> None:
    keeper = PositionKeeper()
    keeper.apply(_fill("f1", side=OrderSide.SELL, qty=50.0, price=20.0))

    pnl = keeper.mark_to_market({AAPL: 22.0}, now=T0)
    assert pnl.by_symbol[0].unrealized_pnl == pytest.approx(-100.0)


def test_fees_are_netted_into_realized_pnl_and_tracked_separately() -> None:
    keeper = PositionKeeper()
    keeper.apply(_fill("f1", qty=100.0, price=10.0, fee=3.0))
    keeper.apply(_fill("f2", side=OrderSide.SELL, qty=100.0, price=11.0, fee=3.3))

    state = keeper.state(AAPL)
    assert state is not None
    assert state.fees == pytest.approx(6.3)
    assert state.realized_pnl == pytest.approx(100.0 - 6.3)
    assert state.gross_realized_pnl == pytest.approx(100.0)


# ------------------------------------------------------------------- idempotency


def test_replaying_the_same_fill_id_does_not_double_count() -> None:
    keeper = PositionKeeper()
    assert keeper.apply(_fill("f1", qty=100.0, price=10.0)) is True
    assert keeper.apply(_fill("f1", qty=100.0, price=10.0)) is False

    state = keeper.state(AAPL)
    assert state is not None
    assert state.qty == 100.0
    assert state.n_fills == 1


def test_replay_from_trade_db_is_idempotent_across_restarts(tmp_path: Path) -> None:
    db = TradeDB(tmp_path / "trades.db")
    order = Order(
        id="venue-1",
        client_id="live-us.stock.AAPL",
        symbol=AAPL,
        side=OrderSide.BUY,
        type=OrderType.MARKET,
        qty=100.0,
        status=OrderStatus.FILLED,
        filled_qty=100.0,
        avg_fill_price=10.0,
        created_at=T0,
    )
    db.record(order)

    keeper = PositionKeeper()
    assert keeper.sync_from_trade_db(db) == 1
    # a restart re-reads the whole journal; the second pass must be a no-op
    assert keeper.sync_from_trade_db(db) == 0

    state = keeper.state(AAPL)
    assert state is not None
    assert state.qty == 100.0


def test_fill_from_order_skips_unfilled_orders() -> None:
    pending = Order(
        client_id="c1", symbol=AAPL, side=OrderSide.BUY, type=OrderType.MARKET, qty=10.0
    )
    assert fill_from_order(pending) is None


def test_fill_from_order_uses_venue_id_then_client_id_as_dedup_key() -> None:
    filled = Order(
        id="venue-9",
        client_id="c1",
        symbol=AAPL,
        side=OrderSide.BUY,
        type=OrderType.MARKET,
        qty=10.0,
        status=OrderStatus.FILLED,
        filled_qty=10.0,
        avg_fill_price=5.0,
    )
    got = fill_from_order(filled)
    assert got is not None
    assert got.fill_id == "venue-9"

    filled.id = None
    got2 = fill_from_order(filled)
    assert got2 is not None
    assert got2.fill_id == "c1"


# ------------------------------------------------------------- mark-to-market / PnL


def test_realized_and_unrealized_split() -> None:
    keeper = PositionKeeper()
    keeper.apply(_fill("f1", qty=100.0, price=10.0))
    keeper.apply(_fill("f2", side=OrderSide.SELL, qty=40.0, price=15.0))

    pnl = keeper.mark_to_market({AAPL: 14.0}, now=T0)
    sym = pnl.by_symbol[0]
    assert sym.realized_pnl == pytest.approx(200.0)
    assert sym.unrealized_pnl == pytest.approx(60.0 * (14.0 - 10.0))
    assert sym.market_value == pytest.approx(60.0 * 14.0)
    assert pnl.realized_pnl == pytest.approx(200.0)
    assert pnl.unrealized_pnl == pytest.approx(240.0)
    assert pnl.complete is True


def test_missing_mark_is_unmarkable_not_zero_and_not_cost() -> None:
    keeper = PositionKeeper()
    keeper.apply(_fill("f1", qty=100.0, price=10.0))

    pnl = keeper.mark_to_market({}, now=T0)
    sym = pnl.by_symbol[0]
    assert sym.mark is None
    assert sym.unrealized_pnl is None  # NOT 0.0, and NOT marked at cost
    assert sym.market_value is None
    assert sym.unmarkable_reason == "missing_mark"
    assert str(AAPL) in pnl.unmarkable
    assert pnl.complete is False
    # the book-level unrealized total refuses to pretend it is whole
    assert pnl.unrealized_pnl is None
    # realized PnL does NOT depend on marks, so it still reports honestly
    assert pnl.realized_pnl == pytest.approx(0.0)


def test_stale_mark_is_not_a_mark() -> None:
    keeper = PositionKeeper()
    keeper.apply(_fill("f1", qty=100.0, price=10.0))
    stale = Mark(price=14.0, ts=T0 - timedelta(seconds=600))

    pnl = keeper.mark_to_market({AAPL: stale}, now=T0, max_staleness_sec=60.0)
    sym = pnl.by_symbol[0]
    assert sym.mark is None
    assert sym.unmarkable_reason == "stale_mark"
    assert pnl.complete is False


def test_fresh_timestamped_mark_is_accepted() -> None:
    keeper = PositionKeeper()
    keeper.apply(_fill("f1", qty=100.0, price=10.0))
    fresh = Mark(price=14.0, ts=T0 - timedelta(seconds=5))

    pnl = keeper.mark_to_market({AAPL: fresh}, now=T0, max_staleness_sec=60.0)
    assert pnl.by_symbol[0].mark == pytest.approx(14.0)
    assert pnl.complete is True


def test_untimestamped_mark_under_a_staleness_budget_cannot_prove_freshness() -> None:
    """With a staleness budget configured, an undated mark is unverifiable — report
    it, never assume it is fresh."""
    keeper = PositionKeeper()
    keeper.apply(_fill("f1", qty=100.0, price=10.0))

    pnl = keeper.mark_to_market({AAPL: 14.0}, now=T0, max_staleness_sec=60.0)
    assert pnl.by_symbol[0].unmarkable_reason == "undated_mark"
    assert pnl.complete is False


def test_non_positive_mark_is_rejected() -> None:
    keeper = PositionKeeper()
    keeper.apply(_fill("f1", qty=100.0, price=10.0))

    pnl = keeper.mark_to_market({AAPL: 0.0}, now=T0)
    assert pnl.by_symbol[0].unmarkable_reason == "bad_mark"


def test_flat_symbol_with_no_mark_is_not_unmarkable() -> None:
    """Zero qty needs no mark — realized history stays, nothing to value."""
    keeper = PositionKeeper()
    keeper.apply(_fill("f1", qty=100.0, price=10.0))
    keeper.apply(_fill("f2", side=OrderSide.SELL, qty=100.0, price=11.0))

    pnl = keeper.mark_to_market({}, now=T0)
    assert pnl.unmarkable == ()
    assert pnl.complete is True
    assert pnl.realized_pnl == pytest.approx(100.0)


# --------------------------------------------------------------------- multi-currency


def test_multi_currency_aggregation_through_injected_fx() -> None:
    keeper = PositionKeeper()
    keeper.apply(_fill("f1", symbol=AAPL, qty=100.0, price=10.0))
    keeper.apply(_fill("f2", symbol=BTC, qty=2.0, price=50_000.0))

    pnl = keeper.mark_to_market(
        {AAPL: 11.0, BTC: 51_000.0},
        now=T0,
        reporting_currency="USD",
        fx={("USDT", "USD"): 0.999},
    )
    per_ccy = {c.currency: c for c in pnl.by_currency}
    assert per_ccy["USD"].unrealized_pnl == pytest.approx(100.0)
    assert per_ccy["USDT"].unrealized_pnl == pytest.approx(2_000.0)
    # 100 USD + 2000 USDT * 0.999
    assert pnl.unrealized_pnl == pytest.approx(100.0 + 2_000.0 * 0.999)
    assert pnl.missing_fx == ()


def test_currencies_are_never_silently_summed_when_fx_is_missing() -> None:
    keeper = PositionKeeper()
    keeper.apply(_fill("f1", symbol=AAPL, qty=100.0, price=10.0))
    keeper.apply(_fill("f2", symbol=BTC, qty=2.0, price=50_000.0))

    pnl = keeper.mark_to_market(
        {AAPL: 11.0, BTC: 51_000.0}, now=T0, reporting_currency="USD", fx=None
    )
    # per-currency detail survives...
    per_ccy = {c.currency: c for c in pnl.by_currency}
    assert per_ccy["USDT"].unrealized_pnl == pytest.approx(2_000.0)
    # ...but the reporting-currency total refuses to exist (never 100 + 2000)
    assert pnl.unrealized_pnl is None
    assert pnl.market_value is None
    assert "USDT" in pnl.missing_fx
    assert pnl.complete is False


def test_missing_fx_raises_when_the_caller_demands_a_complete_book() -> None:
    keeper = PositionKeeper()
    keeper.apply(_fill("f1", symbol=BTC, qty=2.0, price=50_000.0))

    pnl = keeper.mark_to_market({BTC: 51_000.0}, now=T0, reporting_currency="USD", fx=None)
    with pytest.raises(MissingFxRateError):
        pnl.raise_if_incomplete()


def test_unmarkable_raise_if_incomplete_is_a_distinct_error() -> None:
    keeper = PositionKeeper()
    keeper.apply(_fill("f1", symbol=AAPL, qty=100.0, price=10.0))
    pnl = keeper.mark_to_market({}, now=T0)
    with pytest.raises(IncompletePnLError):
        pnl.raise_if_incomplete()


def test_same_currency_needs_no_fx_rate() -> None:
    keeper = PositionKeeper()
    keeper.apply(_fill("f1", symbol=AAPL, qty=100.0, price=10.0))
    keeper.apply(_fill("f2", symbol=MSFT, qty=10.0, price=200.0))

    pnl = keeper.mark_to_market({AAPL: 11.0, MSFT: 210.0}, now=T0, reporting_currency="USD")
    assert pnl.unrealized_pnl == pytest.approx(100.0 + 100.0)
    assert pnl.complete is True


def test_fx_callable_source_is_accepted() -> None:
    keeper = PositionKeeper()
    keeper.apply(_fill("f1", symbol=BTC, qty=2.0, price=50_000.0))

    def rate(base: str, quote: str) -> float | None:
        return 0.5 if (base, quote) == ("USDT", "USD") else None

    pnl = keeper.mark_to_market({BTC: 51_000.0}, now=T0, reporting_currency="USD", fx=rate)
    assert pnl.unrealized_pnl == pytest.approx(1_000.0)


# ------------------------------------------------------------------ break taxonomy


def test_clean_reconcile_reports_no_breaks() -> None:
    broker = FakeBroker(
        positions=[Position(symbol=AAPL, qty=100.0, avg_price=10.0, market_price=11.0)],
        cash=1_000.0,
    )
    mon = _monitor(broker, {AAPL: 11.0})
    mon.keeper.apply(_fill("f1", qty=100.0, price=10.0))

    report = mon.reconcile(now=T0)
    assert report.status is ReconcileStatus.CLEAN
    assert report.breaks == ()
    assert report.summary().startswith("CLEAN")


def test_quantity_break() -> None:
    broker = FakeBroker(
        positions=[Position(symbol=AAPL, qty=90.0, avg_price=10.0, market_price=11.0)],
        cash=1_000.0,
    )
    mon = _monitor(broker, {AAPL: 11.0})
    mon.keeper.apply(_fill("f1", qty=100.0, price=10.0))

    report = mon.reconcile(now=T0)
    assert report.status is ReconcileStatus.BREAK
    kinds = {b.kind for b in report.breaks}
    assert BreakKind.QUANTITY in kinds
    qty_break = next(b for b in report.breaks if b.kind is BreakKind.QUANTITY)
    assert qty_break.expected == pytest.approx(100.0)
    assert qty_break.realized == pytest.approx(90.0)
    assert qty_break.delta == pytest.approx(-10.0)


def test_price_break_on_average_cost_disagreement() -> None:
    broker = FakeBroker(
        positions=[Position(symbol=AAPL, qty=100.0, avg_price=12.0, market_price=11.0)],
        cash=1_000.0,
    )
    mon = _monitor(broker, {AAPL: 11.0})
    mon.keeper.apply(_fill("f1", qty=100.0, price=10.0))

    report = mon.reconcile(now=T0)
    assert BreakKind.PRICE in {b.kind for b in report.breaks}


def test_price_break_tolerance_absorbs_a_sub_bps_rounding_difference() -> None:
    broker = FakeBroker(
        positions=[Position(symbol=AAPL, qty=100.0, avg_price=10.0001, market_price=11.0)],
        cash=1_000.0,
    )
    mon = _monitor(broker, {AAPL: 11.0})
    mon.keeper.apply(_fill("f1", qty=100.0, price=10.0))

    report = mon.reconcile(now=T0)
    assert BreakKind.PRICE not in {b.kind for b in report.breaks}


def test_unknown_position_break_when_broker_holds_what_we_do_not() -> None:
    broker = FakeBroker(
        positions=[Position(symbol=MSFT, qty=5.0, avg_price=200.0, market_price=200.0)],
        cash=1_000.0,
    )
    mon = _monitor(broker, {MSFT: 200.0})

    report = mon.reconcile(now=T0)
    brk = next(b for b in report.breaks if b.kind is BreakKind.UNKNOWN_POSITION)
    assert brk.symbol == str(MSFT)
    assert brk.expected == pytest.approx(0.0)
    assert brk.realized == pytest.approx(5.0)


def test_unknown_position_break_when_we_hold_what_the_broker_does_not() -> None:
    broker = FakeBroker(positions=[], cash=1_000.0)
    mon = _monitor(broker, {AAPL: 11.0})
    mon.keeper.apply(_fill("f1", qty=100.0, price=10.0))

    report = mon.reconcile(now=T0)
    brk = next(b for b in report.breaks if b.kind is BreakKind.UNKNOWN_POSITION)
    assert brk.expected == pytest.approx(100.0)
    assert brk.realized == pytest.approx(0.0)


def test_pnl_break_when_broker_equity_disagrees_with_marked_book() -> None:
    broker = FakeBroker(
        positions=[Position(symbol=AAPL, qty=100.0, avg_price=10.0, market_price=11.0)],
        cash=1_000.0,
        equity=5_000.0,  # 1000 cash + 1100 marked != 5000
    )
    mon = _monitor(broker, {AAPL: 11.0})
    mon.keeper.apply(_fill("f1", qty=100.0, price=10.0))

    report = mon.reconcile(now=T0)
    assert BreakKind.PNL in {b.kind for b in report.breaks}
    assert report.expected_equity == pytest.approx(2_100.0)
    assert report.broker_equity == pytest.approx(5_000.0)


def test_unmarkable_break_is_loud_by_default() -> None:
    broker = FakeBroker(
        positions=[Position(symbol=AAPL, qty=100.0, avg_price=10.0, market_price=None)],
        cash=1_000.0,
    )
    mon = _monitor(broker, {})
    mon.keeper.apply(_fill("f1", qty=100.0, price=10.0))

    report = mon.reconcile(now=T0)
    assert BreakKind.UNMARKABLE in {b.kind for b in report.breaks}
    assert report.status is ReconcileStatus.BREAK


def test_unmarkable_can_be_downgraded_but_only_by_explicit_config() -> None:
    broker = FakeBroker(
        positions=[Position(symbol=AAPL, qty=100.0, avg_price=10.0, market_price=None)],
        cash=1_000.0,
    )
    mon = _monitor(
        broker,
        {},
        tolerance=ReconcileTolerance(unmarkable_is_break=False, equity_is_break=False),
    )
    mon.keeper.apply(_fill("f1", qty=100.0, price=10.0))

    report = mon.reconcile(now=T0)
    assert report.status is ReconcileStatus.CLEAN
    # even downgraded, the fact is still recorded — never erased
    assert str(AAPL) in report.pnl.unmarkable


def test_missing_fx_break() -> None:
    broker = FakeBroker(
        positions=[Position(symbol=BTC, qty=2.0, avg_price=50_000.0, market_price=51_000.0)],
        cash=0.0,
    )
    mon = _monitor(broker, {BTC: 51_000.0}, fx={})
    mon.keeper.apply(_fill("f1", symbol=BTC, qty=2.0, price=50_000.0))

    report = mon.reconcile(now=T0)
    assert BreakKind.MISSING_FX in {b.kind for b in report.breaks}


# ------------------------------------------------------------------ tolerance config


def test_tolerance_is_explicit_config_not_a_buried_magic_number() -> None:
    broker = FakeBroker(
        positions=[Position(symbol=AAPL, qty=99.999, avg_price=10.0, market_price=11.0)],
        cash=1_000.0,
    )
    mon_tight = _monitor(broker, {AAPL: 11.0}, tolerance=ReconcileTolerance(qty_abs=1e-9))
    mon_tight.keeper.apply(_fill("f1", qty=100.0, price=10.0))
    assert mon_tight.reconcile(now=T0).status is ReconcileStatus.BREAK

    mon_loose = _monitor(broker, {AAPL: 11.0}, tolerance=ReconcileTolerance(qty_abs=0.01))
    mon_loose.keeper.apply(_fill("f1", qty=100.0, price=10.0))
    loose = mon_loose.reconcile(now=T0)
    assert BreakKind.QUANTITY not in {b.kind for b in loose.breaks}


def test_default_qty_tolerance_matches_boot_reconcile() -> None:
    """The resident reconcile must be consistent with the boot gate (qs-lve.3),
    not a rival with its own private idea of 'equal'."""
    from quant.execution.boot_reconcile import _QTY_TOL

    assert ReconcileTolerance().qty_abs == _QTY_TOL


# ---------------------------------------------------------------------- ledger write


def test_clean_run_writes_a_ledger_event(tmp_path: Path) -> None:
    """Absence of a break must be EVIDENCE, not silence — qs-av1's whole ask."""
    broker = FakeBroker(
        positions=[Position(symbol=AAPL, qty=100.0, avg_price=10.0, market_price=11.0)],
        cash=1_000.0,
    )
    root = tmp_path / "reconcile_ledger"
    mon = _monitor(broker, {AAPL: 11.0}, ledger_root=root)
    mon.keeper.apply(_fill("f1", qty=100.0, price=10.0))

    report = mon.reconcile(now=T0)
    assert report.ledger_path is not None
    assert report.ledger_path.exists()

    df = load_reconcile_ledger(root)
    assert len(df) == 1
    row = df.iloc[0]
    assert row["status"] == "clean"
    assert row["kind"] == "live_reconcile"
    assert int(row["n_breaks"]) == 0
    assert row["book"] == "unit"
    assert float(row["unrealized_pnl"]) == pytest.approx(100.0)


def test_broken_run_writes_a_ledger_event_with_the_taxonomy(tmp_path: Path) -> None:
    broker = FakeBroker(
        positions=[Position(symbol=AAPL, qty=90.0, avg_price=10.0, market_price=11.0)],
        cash=1_000.0,
    )
    root = tmp_path / "reconcile_ledger"
    mon = _monitor(broker, {AAPL: 11.0}, ledger_root=root)
    mon.keeper.apply(_fill("f1", qty=100.0, price=10.0))

    mon.reconcile(now=T0)
    df = load_reconcile_ledger(root)
    row = df.iloc[0]
    assert row["status"] == "break"
    assert "quantity" in str(row["break_kinds"])
    assert int(row["n_breaks"]) >= 1
    assert "quantity" in str(row["breaks_json"])


def test_ledger_write_is_idempotent_for_the_same_run_id(tmp_path: Path) -> None:
    broker = FakeBroker(
        positions=[Position(symbol=AAPL, qty=100.0, avg_price=10.0, market_price=11.0)],
        cash=1_000.0,
    )
    root = tmp_path / "reconcile_ledger"
    mon = _monitor(broker, {AAPL: 11.0}, ledger_root=root)
    mon.keeper.apply(_fill("f1", qty=100.0, price=10.0))

    mon.reconcile(now=T0, run_id="daily-2026-07-26")
    mon.reconcile(now=T0, run_id="daily-2026-07-26")
    assert len(load_reconcile_ledger(root)) == 1


def test_no_ledger_root_means_no_write_but_still_a_typed_report() -> None:
    broker = FakeBroker(positions=[], cash=0.0)
    mon = _monitor(broker, {})
    report = mon.reconcile(now=T0)
    assert report.ledger_path is None
    assert report.status is ReconcileStatus.CLEAN


def test_load_reconcile_ledger_on_an_empty_root_is_empty(tmp_path: Path) -> None:
    assert load_reconcile_ledger(tmp_path / "nope").empty


# ------------------------------------------------------------------------- notify


def test_notify_does_not_fire_on_a_clean_run() -> None:
    broker = FakeBroker(
        positions=[Position(symbol=AAPL, qty=100.0, avg_price=10.0, market_price=11.0)],
        cash=1_000.0,
    )
    sink = RecordingSink()
    mon = _monitor(broker, {AAPL: 11.0}, sink=sink)
    mon.keeper.apply(_fill("f1", qty=100.0, price=10.0))

    mon.reconcile(now=T0)
    assert sink.events == []


def test_notify_does_not_fire_for_a_within_tolerance_drift() -> None:
    broker = FakeBroker(
        positions=[Position(symbol=AAPL, qty=99.999, avg_price=10.0, market_price=11.0)],
        cash=1_000.0,
    )
    sink = RecordingSink()
    mon = _monitor(
        broker,
        {AAPL: 11.0},
        tolerance=ReconcileTolerance(qty_abs=0.01, equity_rel=1.0, equity_abs=1e9),
        sink=sink,
    )
    mon.keeper.apply(_fill("f1", qty=100.0, price=10.0))

    assert mon.reconcile(now=T0).status is ReconcileStatus.CLEAN
    assert sink.events == []


def test_notify_fires_past_tolerance() -> None:
    broker = FakeBroker(
        positions=[Position(symbol=AAPL, qty=90.0, avg_price=10.0, market_price=11.0)],
        cash=1_000.0,
    )
    sink = RecordingSink()
    mon = _monitor(broker, {AAPL: 11.0}, sink=sink)
    mon.keeper.apply(_fill("f1", qty=100.0, price=10.0))

    mon.reconcile(now=T0)
    assert len(sink.events) == 1
    event = sink.events[0]
    assert event.kind == "live_reconcile"
    assert event.level is Level.ERROR
    assert "quantity" in str(event.data["break_kinds"])
    assert event.data["book"] == "unit"


def test_notify_clean_is_opt_in() -> None:
    broker = FakeBroker(
        positions=[Position(symbol=AAPL, qty=100.0, avg_price=10.0, market_price=11.0)],
        cash=1_000.0,
    )
    sink = RecordingSink()
    mon = LivePositionMonitor(
        broker=broker,
        marks_source=lambda: {AAPL: 11.0},
        notifier=NotificationManager([sink]),
        notify_clean=True,
        book="unit",
    )
    mon.keeper.apply(_fill("f1", qty=100.0, price=10.0))
    mon.reconcile(now=T0)
    assert len(sink.events) == 1
    assert sink.events[0].level is Level.INFO


def test_reconcile_notification_maps_clean_to_info() -> None:
    broker = FakeBroker(
        positions=[Position(symbol=AAPL, qty=100.0, avg_price=10.0, market_price=11.0)],
        cash=1_000.0,
    )
    mon = _monitor(broker, {AAPL: 11.0})
    mon.keeper.apply(_fill("f1", qty=100.0, price=10.0))
    note = reconcile_notification(mon.reconcile(now=T0))
    assert note.level is Level.INFO


def test_a_failing_sink_never_breaks_the_reconcile() -> None:
    class BadSink:
        def send(self, event: Notification) -> None:
            raise RuntimeError("channel down")

    broker = FakeBroker(positions=[], cash=1_000.0)
    mon = LivePositionMonitor(
        broker=broker,
        marks_source=lambda: {AAPL: 11.0},
        notifier=NotificationManager([BadSink()]),
        book="unit",
    )
    mon.keeper.apply(_fill("f1", qty=100.0, price=10.0))
    assert mon.reconcile(now=T0).status is ReconcileStatus.BREAK
