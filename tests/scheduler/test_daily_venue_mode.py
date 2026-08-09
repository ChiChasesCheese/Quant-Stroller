"""venue_mode on the production book path (qs-e1nu.8) — tests as spec.

``daily._run_book_path`` is the entire body of ``daily_flow(book=...)``. Before this
ticket both of its branches said ``PaperBroker(...)`` outright, so ADR-0008's one venue
switch (``broker_factory.resolve_brokers``) was unreachable from the only production book
routine there is: an operator who set ``venue_mode=sandbox``/``live`` got a fully
successful-looking in-memory simulation.

Two properties are pinned here, and they pull in opposite directions on purpose:

1. **paper is bit-identical.** Routing construction through the factory must not move a
   single number. The twin below builds the broker the way the pre-qs-e1nu.8 code did —
   same class, same arguments — and every field of ``TickResult`` plus the persisted
   ``TradeDB`` snapshot must match, across TWO days so the qs-1kr rehydrate path is in
   the comparison rather than just the cold start.
2. **non-paper is fail-closed.** Any refusal must arrive as a failed ``RoutineResult``
   with zero orders, never as a silent paper fill and never as an exception that escapes
   the flow (an escaping exception skips ``publish_routine_alerts``, which is what makes
   the drift visible at all).

Hermetic: injected marks/weights, no DuckDB, no network, no venue.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from quant.broker.base import BaseBroker
from quant.broker.paper import PaperBroker
from quant.config import Settings
from quant.core.symbols import Symbol
from quant.core.types import Order, Position
from quant.execution import broker_factory
from quant.execution.boot_reconcile import (
    BootClearance,
    BootClearanceError,
    require_aligned_boot,
)
from quant.execution.broker_factory import LiveBrokerConfigError
from quant.execution.engine import LiveEngine, TickResult
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter
from quant.execution.trade_db import TradeDB
from quant.papertrack import BookSpec, Schedule
from quant.scheduler.flows.daily import _run_book_path, rebalance_book

AAA = Symbol.parse("us.stock.AAA")


def _spec(**overrides: Any) -> BookSpec:
    kwargs: dict[str, Any] = dict(
        name="venue_mode_spec",
        market="us.stock",
        universe=("AAA",),
        target_weights=lambda panel, asof, field: {"AAA": 0.50},
        schedule=Schedule.daily(),
        initial_cash=100_000.0,
        max_position_pct=0.60,
        max_gross_exposure=1.0,
        slippage_bps=0.0,
        min_trade_notional=0.0,
        expected_fee_bps=0.0,
    )
    kwargs.update(overrides)
    return BookSpec(**kwargs)


def _run(spec: BookSpec, tmp_path: Path, *, day: int, mark: float, db: str = "trades.db") -> Any:
    return _run_book_path(
        spec,
        cash=100_000.0,
        marks={"us.stock.AAA": mark},
        target_weights={"AAA": 0.50},
        panel=None,
        asof=None,
        mark_field="close",
        now=datetime(2024, 6, day, 16, 0, tzinfo=UTC),
        fetch_lookback_days=5,
        trade_db_path=tmp_path / db,
        fill_log_path=tmp_path / "fills.jsonl",
    )


def _pre_change_twin(spec: BookSpec, tmp_path: Path, *, day: int, mark: float) -> TickResult:
    """The pre-qs-e1nu.8 assembly, verbatim: name the class, pass the same arguments.

    What this twin reproduces is the part this ticket CHANGED — the venue-construction
    block ``_run_book_path`` used to have inline (``PaperBroker(...)`` → ``BrokerRouter``
    → the boot gate) — and then hands off to ``rebalance_book`` exactly as the old code
    did. It is deliberately NOT an independent reimplementation of the whole path: it does
    call ``rebalance_book``, which this PR also touched, so this comparison alone cannot
    catch a regression that lives INSIDE ``rebalance_book`` (its one change is the
    clearance branch, pinned separately in section 3).

    Stated precisely so the claim survives review: what is proven here is *the venue
    switch moved no number in paper mode*, not *nothing in daily changed*.
    """
    db = TradeDB(tmp_path / "twin.db")
    snapshot = db.load_account()
    if snapshot is not None:
        snap_cash, snap_positions = snapshot
        broker = PaperBroker(
            initial_cash=snap_cash, slippage_bps=spec.slippage_bps, positions=snap_positions
        )
    else:
        broker = PaperBroker(initial_cash=100_000.0, slippage_bps=spec.slippage_bps)
    clearance = require_aligned_boot(BrokerRouter([broker]), db)
    now = datetime(2024, 6, day, 16, 0, tzinfo=UTC)
    tick, _ = rebalance_book(
        spec,
        marks={"us.stock.AAA": mark},
        target_weights={"AAA": 0.50},
        now=now,
        broker=broker,
        manager=None,
        equity_curve=db.load_equity_curve(),
        clearance=clearance,
    )
    acct = broker.account()
    db.save_account(acct.cash, broker.positions())
    db.save_equity_point(now, acct.equity)
    for order in tick.submitted:
        db.record(order, book=spec.name)
    return tick


def _comparable(tick: TickResult) -> dict[str, Any]:
    """Every field of a ``TickResult``, with ``Order``s flattened minus their random ids.

    ``order.id`` is a fresh ``uuid4`` per submit and ``created_at`` is wall clock, so both
    differ between two runs of identical code — excluding them is what makes "bit-identical"
    a statement about the book instead of about the RNG. Everything else is compared, so a
    new field added to ``TickResult`` later joins this comparison automatically.

    **Exactly two exclusions, and no more.** An earlier revision also popped
    ``arrival_price``, which review showed to be both unnecessary (the comparison passes
    without it) and the single worst field to drop silently: it is the one field on an
    ``Order`` that a change of venue construction would move, i.e. precisely the execution
    quality this file exists to prove did not move.
    """

    def _order(o: Order) -> dict[str, Any]:
        d = o.model_dump()
        d.pop("id", None)
        d.pop("created_at", None)
        return d

    return {
        "submitted": [_order(o) for o in tick.submitted],
        "blocked": [(_order(o), why) for o, why in tick.blocked],
        "rejected": [(_order(o), why) for o, why in tick.rejected],
        "skipped": tick.skipped,
        "locked": tick.locked,
        "fills": [asdict(f) for f in tick.fills],
        "equity": tick.equity,
    }


def _snapshot(db_path: Path) -> tuple[float, dict[str, float]]:
    db = TradeDB(db_path)
    account = db.load_account()
    assert account is not None
    cash, positions = account
    return cash, {str(p.symbol): p.qty for p in positions}


# ------------------------------------------------------------- 1. paper is bit-identical


def test_paper_mode_is_bit_identical_to_the_pre_venue_switch_assembly(tmp_path: Path) -> None:
    """The gold standard: routing through ``resolve_brokers`` moved nothing.

    Day 1 opens from cash; day 2 rehydrates from the persisted snapshot at a doubled mark
    (so the tick is a genuine resize, not a no-op band skip) — the branch that actually
    carries state across a Prefect process boundary.
    """
    spec = _spec()

    for day, mark in ((3, 100.0), (4, 200.0)):
        result = _run(spec, tmp_path, day=day, mark=mark)
        mine = _last_tick()
        twin = _pre_change_twin(spec, tmp_path, day=day, mark=mark)

        assert result.ok
        # non-vacuous: two equal EMPTY ticks would satisfy the comparison below while
        # proving nothing about the path.
        assert len(mine.submitted) == 1
        assert _comparable(mine) == _comparable(twin)
        assert _snapshot(tmp_path / "trades.db") == _snapshot(tmp_path / "twin.db")

    # and the audit trail matches order for order, book attribution included
    my_orders = TradeDB(tmp_path / "trades.db").orders()
    twin_orders = TradeDB(tmp_path / "twin.db").orders()
    assert [(o.symbol, o.side, o.qty, o.status) for o in my_orders] == [
        (o.symbol, o.side, o.qty, o.status) for o in twin_orders
    ]
    assert len(my_orders) == 2


_TICKS: list[TickResult] = []


def _last_tick() -> TickResult:
    """The real ``TickResult`` the production path just produced (see ``_capture_ticks``)."""
    assert _TICKS, "no tick captured — the spy is not installed"
    return _TICKS[-1]


@pytest.fixture(autouse=True)
def _capture_ticks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Capture the real ``TickResult`` the production path produced.

    ``_run_book_path`` only returns a summary ``RoutineResult``; comparing summaries would
    make "bit-identical" mean "the two counts agree", which is a much weaker claim than
    the one this file is here to make.
    """
    import quant.scheduler.flows.daily as daily_mod

    _TICKS.clear()
    real = daily_mod.place_book_orders.fn

    def _spy(*args: Any, **kwargs: Any) -> TickResult:
        tick = real(*args, **kwargs)
        _TICKS.append(tick)
        return tick

    monkeypatch.setattr(daily_mod.place_book_orders, "fn", _spy)


# ------------------------------------------------------------- 2. non-paper is fail-closed


@pytest.fixture
def sandbox_no_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    """``venue_mode='sandbox'`` with no Alpaca credentials.

    A constructed ``Settings`` rather than ``monkeypatch.setenv`` + ``cache_clear``:
    ``Settings`` reads the repo-root ``.env``, where a developer machine often has real
    keys — a test that deletes env vars passes locally and means nothing.
    """
    cfg = Settings(venue_mode="sandbox", alpaca_api_key="", alpaca_api_secret="")
    monkeypatch.setattr(broker_factory, "_settings", lambda: cfg)


def test_a_sandbox_book_reports_a_failed_routine_instead_of_filling_on_paper(
    tmp_path: Path, sandbox_no_keys: None
) -> None:
    """The whole point of the ticket: the switch is reachable, so a misconfigured live
    venue is a refusal with zero orders — not a successful-looking simulation."""
    result = _run(_spec(), tmp_path, day=3, mark=100.0)

    assert result.ok is False
    assert result.n_output == 0
    assert result.data["venue"] == "rejected"
    assert result.data["venue_mode"] == "sandbox"
    assert "Alpaca API credentials not set" in result.detail
    assert not (tmp_path / "trades.db").exists() or TradeDB(tmp_path / "trades.db").orders() == []


def test_a_real_venue_without_persisted_local_state_is_refused(
    tmp_path: Path, sandbox_no_keys: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ "Reconciled against nothing" is the same claim as "never reconciled".

    Keys are made available here so the refusal cannot be the credential gate wearing a
    different hat — the broker would build; what is missing is the local state the boot
    reconcile diffs it against.
    """
    monkeypatch.setattr(
        broker_factory,
        "_settings",
        lambda: Settings(venue_mode="sandbox", alpaca_api_key="k", alpaca_api_secret="s"),
    )

    result = _run_book_path(
        _spec(),
        cash=100_000.0,
        marks={"us.stock.AAA": 100.0},
        target_weights={"AAA": 0.50},
        panel=None,
        asof=None,
        mark_field="close",
        now=datetime(2024, 6, 3, 16, 0, tzinfo=UTC),
        fetch_lookback_days=5,
        trade_db_path=None,
        fill_log_path=tmp_path / "fills.jsonl",
    )

    assert result.ok is False
    assert result.n_output == 0
    assert "needs a trade_db_path" in result.detail


def test_the_factory_refuses_to_seed_a_real_venue_with_local_positions() -> None:
    """A real venue's own positions are the truth. Seeding it from local state would
    fabricate exactly the agreement ``boot_reconcile`` exists to test for, so this is a
    hard reject rather than a silently ignored argument."""
    with pytest.raises(LiveBrokerConfigError, match="refusing to seed a real venue"):
        broker_factory.resolve_brokers(
            "us.stock",
            mode="sandbox",
            positions=[Position(symbol=AAA, qty=10.0, avg_price=100.0)],
            settings=Settings(venue_mode="sandbox", alpaca_api_key="k", alpaca_api_secret="s"),
        )


# ------------------------------------------- 3. the relaxed reject is not a laxer reject


class _NotPaper(BaseBroker):
    """A venue that is not a paper venue and holds nothing — enough to reach the gate."""

    name = "not-paper"
    supported_markets = ("us.stock",)

    def submit(self, order: Order) -> Order:  # pragma: no cover - never reached
        raise AssertionError("a rejected venue must never receive an order")

    def cancel(self, order_id: str) -> None:  # pragma: no cover
        raise NotImplementedError

    def positions(self) -> list[Position]:
        return []

    def account(self) -> Any:
        from quant.core.types import Account

        return Account(cash=100_000.0, equity=100_000.0, currency="USD", positions=[])


def test_a_non_paper_broker_without_a_clearance_is_refused(tmp_path: Path) -> None:
    """``place_book_orders`` used to ``TypeError`` on every non-``PaperBroker``, which is
    the single line that pinned the path to paper. What replaced it is stricter, not
    laxer: prove you reconciled THIS venue."""
    with pytest.raises(BootClearanceError, match="needs a BootClearance"):
        rebalance_book(
            _spec(),
            marks={"us.stock.AAA": 100.0},
            target_weights={"AAA": 0.50},
            broker=_NotPaper(),
        )


def test_a_non_paper_broker_with_another_venues_clearance_is_refused(tmp_path: Path) -> None:
    """A genuine clearance for a DIFFERENT venue must not travel."""
    other = _NotPaper()
    clearance = require_aligned_boot(BrokerRouter([other]), TradeDB(tmp_path / "other.db"))

    with pytest.raises(BootClearanceError, match="does not transfer between venues"):
        rebalance_book(
            _spec(),
            marks={"us.stock.AAA": 100.0},
            target_weights={"AAA": 0.50},
            broker=_NotPaper(),
            clearance=clearance,
        )


def test_a_non_paper_broker_with_its_own_clearance_is_accepted(tmp_path: Path) -> None:
    """Positive control on the direction that matters: the gate does open for a venue
    that really was reconciled, or the two refusals above would prove nothing."""
    broker = _NotPaper()
    clearance = require_aligned_boot(BrokerRouter([broker]), TradeDB(tmp_path / "mine.db"))

    tick, used = rebalance_book(
        _spec(),
        marks={"us.stock.AAA": 100.0},
        target_weights={"AAA": 0.0},  # zero target: no order reaches the stub's submit
        broker=broker,
        clearance=clearance,
    )

    assert used is broker
    assert tick.submitted == []


def test_the_simulated_venue_exemption_still_covers_a_paper_broker() -> None:
    """The paper path keeps its named exemption — no clearance required, no behavior
    change (this is what "bit-identical" rests on at the ``rebalance_book`` seam)."""
    tick, broker = rebalance_book(
        _spec(),
        marks={"us.stock.AAA": 100.0},
        target_weights={"AAA": 0.50},
        broker=PaperBroker(initial_cash=100_000.0, slippage_bps=0.0),
    )

    assert len(tick.submitted) == 1
    assert isinstance(broker, PaperBroker)


def test_an_engine_over_a_paper_broker_still_needs_no_reconcile() -> None:
    """Guard against over-tightening: ``LiveEngine`` must still accept the exemption, or
    every hermetic driver in the repo would need a fake venue to reconcile against."""
    engine = LiveEngine(
        BrokerRouter([PaperBroker(initial_cash=1.0)]),
        RiskManager(),
        clearance=BootClearance.for_simulated_venue("spec: in-process PaperBroker"),
    )

    assert engine.clearance.reconciled is False


# ---------------------------------------------- 4. a halted day is visible at flow level


def _flow(tmp_path: Path, *, day: int, mark: float, **kwargs: Any) -> list[Any]:
    from quant.scheduler.flows.daily import daily_flow

    return daily_flow(
        book=_spec(),
        marks={"us.stock.AAA": mark},
        target_weights={"AAA": 0.50},
        cash=100_000.0,
        run_patrol=False,
        now=datetime(2024, 6, day, 16, 0, tzinfo=UTC),
        trade_db_path=tmp_path / "trades.db",
        alert_path=tmp_path / "routine_alerts.jsonl",
        **kwargs,
    )


def _halt_the_next_day(tmp_path: Path) -> None:
    """Journal an in-flight order this book never issued — the crash-recovery shape
    ``TradeDB.open_orders`` exists to surface, and the drift that fails the boot gate."""
    from quant.core.types import OrderSide, OrderStatus, OrderType

    TradeDB(tmp_path / "trades.db").record_submit(
        Order(
            client_id="ghost-1",
            symbol=AAA,
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            qty=10.0,
            limit_price=100.0,
            status=OrderStatus.OPEN,
        ),
        book=_spec().name,
    )


def test_a_normal_day_publishes_nothing_extra(tmp_path: Path) -> None:
    """The happy path stays byte-identical: no flow-summary row, so a green day's alert
    stream is exactly what it was before qs-e1nu.8."""
    out = _flow(tmp_path, day=3, mark=100.0)

    assert [r.name for r in out] == ["book-rebalance"]
    assert out[0].ok is True


def test_a_halted_day_adds_a_flow_level_failure(tmp_path: Path) -> None:
    """The HALT used to land ONLY on ``book-rebalance``: the Prefect run still ended
    Completed, so an operator watching flow state saw green on a day the book sent
    nothing, and had to already know to grep the alert JSONL."""
    _flow(tmp_path, day=3, mark=100.0)
    _halt_the_next_day(tmp_path)

    out = _flow(tmp_path, day=4, mark=200.0)

    book = next(r for r in out if r.name == "book-rebalance")
    assert book.ok is False and book.n_output == 0

    summary = next(r for r in out if r.name == "flow-summary")
    assert summary.ok is False
    assert summary.data["halted"] == ["book-rebalance"]
    assert "boot reconcile HALT" in summary.detail

    # and it reached the durable outlet at ERROR, not just the return value
    lines = (tmp_path / "routine_alerts.jsonl").read_text().splitlines()
    assert any('"flow-summary"' in ln and '"error"' in ln.lower() for ln in lines)


def test_opting_in_turns_a_halted_day_into_a_failed_flow(tmp_path: Path) -> None:
    """The red-light option for a desk that watches flow state. It raises AFTER
    publishing — a raise that skipped the alert stream would trade one blind spot for a
    worse one."""
    from quant.scheduler.flows.daily import TradingHaltedError

    _flow(tmp_path, day=3, mark=100.0, raise_on_trading_failure=True)
    _halt_the_next_day(tmp_path)

    with pytest.raises(TradingHaltedError, match="trading halted"):
        _flow(tmp_path, day=4, mark=200.0, raise_on_trading_failure=True)

    assert '"flow-summary"' in (tmp_path / "routine_alerts.jsonl").read_text()


def test_a_patrol_failure_alone_is_not_a_trading_halt() -> None:
    """ "We could not check something" and "the desk did not trade" are different
    conversations — only the trading half raises the flow-level flag."""
    from quant.scheduler.flows.daily import RoutineResult, summarize_trading_failures

    patrol_only = [
        RoutineResult(name="book-rebalance", ok=True, n_output=1, detail="fine"),
        RoutineResult(name="data-health", ok=False, n_output=0, detail="store empty"),
    ]

    assert summarize_trading_failures(patrol_only) == []


# ---------------------------------- 5. even the NON-PROD demo goes through the switch


def test_the_demo_broker_comes_from_the_venue_switch() -> None:
    """The third and last direct ``PaperBroker(...)`` in ``daily``. One answer to "which
    broker does this process trade through", everywhere — including non-prod."""
    from quant.scheduler.flows.daily import demo_broker

    broker = demo_broker("us.stock", cash=50_000.0, mode="paper")

    assert isinstance(broker, PaperBroker)
    assert broker.account().cash == 50_000.0


def test_the_demo_refuses_to_run_against_a_real_venue(monkeypatch: pytest.MonkeyPatch) -> None:
    """A demo places orders from a toy signal. Until qs-e1nu.8 the only thing between it
    and a real venue was that the line said ``PaperBroker(...)`` — a guarantee about the
    code as written, not about the configuration it runs under.

    The factory is stubbed rather than driven through real credentials on purpose. A
    version of this test that set ``alpaca_api_key='k'`` and let ``resolve_brokers`` build
    an actual ``AlpacaBroker`` passed locally (a developer ``.env`` has real keys) and
    failed in CI with ``RuntimeError: ALPACA_API_KEY not set`` — ``AlpacaBroker.__init__``
    reads ``settings()`` itself, not the patched factory settings. The claim here is about
    what ``demo_broker`` does with a non-paper broker, so the broker is handed to it
    directly and no credential path is involved at all.
    """
    import quant.scheduler.flows.daily as daily_mod
    from quant.scheduler.flows.daily import demo_broker

    monkeypatch.setattr(daily_mod, "resolve_brokers", lambda market, **kw: [_NotPaper()])

    with pytest.raises(LiveBrokerConfigError, match="never runs against a real venue"):
        demo_broker("us.stock", cash=50_000.0)


def test_the_demo_asks_the_switch_which_venue_it_would_get(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The other half: the reject above only means anything if the mode reaching the
    factory is the CONFIGURED one — a `demo_broker` that hard-coded ``mode='paper'`` would
    pass the test above forever while consulting nothing."""
    import quant.scheduler.flows.daily as daily_mod
    from quant.scheduler.flows.daily import demo_broker

    seen: list[Any] = []

    def _spy(market: str, **kw: Any) -> list[BaseBroker]:
        seen.append((market, kw.get("mode")))
        return [PaperBroker(initial_cash=float(kw.get("initial_cash", 0.0)))]

    monkeypatch.setattr(daily_mod, "resolve_brokers", _spy)
    monkeypatch.setattr(
        broker_factory, "_settings", lambda: Settings(venue_mode="sandbox", alpaca_api_key="")
    )

    demo_broker("us.stock", cash=50_000.0)

    assert seen == [("us.stock", "sandbox")]


def test_place_paper_orders_checks_its_venue_at_runtime() -> None:
    """``boot_reconcile``'s own list called this the weakest of the five exemption users:
    ``broker: PaperBroker`` was an ANNOTATION, and an annotation is not a guarantee to a
    runtime caller. The exemption it mints claims the venue is in-process; one
    ``isinstance`` makes that claim structural."""
    from quant.scheduler.flows.daily import place_paper_orders

    with pytest.raises(LiveBrokerConfigError, match="NON-PROD SMA demo"):
        place_paper_orders.fn({"us.stock.AAA": 1}, _NotPaper())


# -------------------------------- 6. the non-paper HAPPY path, end to end and hermetic


class _RecordingVenue(BaseBroker):
    """A stand-in for a real venue: fills at the mark, remembers positions and orders.

    Not a ``PaperBroker`` subclass, deliberately — the whole question is what happens to a
    broker the old ``isinstance(broker, PaperBroker)`` reject would have refused. A real
    Alpaca/CCXT adapter cannot be constructed in a hermetic test, so this is the only way
    the ``sandbox``/``live`` SUCCESS path gets covered at all; without it the branch is
    exercised only by its two refusals, which is how a fail-closed path stays fail-shut.
    """

    name = "recording-venue"
    supported_markets = ("us.stock",)

    def __init__(self, cash: float) -> None:
        self._cash = cash
        self._pos: dict[str, Position] = {}
        self._marks: dict[str, float] = {}
        self.received: list[Order] = []

    def set_mark(self, symbol: Symbol, price: float) -> None:
        self._marks[str(symbol)] = price

    def submit(self, order: Order) -> Order:
        from quant.core.types import OrderSide, OrderStatus

        self.received.append(order)
        px = self._marks[str(order.symbol)]
        signed = order.qty if order.side is OrderSide.BUY else -order.qty
        held = self._pos.get(str(order.symbol))
        qty = (held.qty if held else 0.0) + signed
        self._cash -= signed * px
        self._pos[str(order.symbol)] = Position(
            symbol=order.symbol, qty=qty, avg_price=px, market_price=px
        )
        order.id = f"venue-{len(self.received)}"
        order.status = OrderStatus.FILLED
        order.filled_qty = order.qty
        order.avg_fill_price = px
        return order

    def cancel(self, order_id: str) -> None:  # pragma: no cover
        raise NotImplementedError

    def positions(self) -> list[Position]:
        return [p for p in self._pos.values() if p.qty != 0.0]

    def account(self) -> Any:
        from quant.core.types import Account

        held = sum(p.qty * self._marks[str(p.symbol)] for p in self.positions())
        return Account(
            cash=self._cash, equity=self._cash + held, currency="USD", positions=self.positions()
        )


def test_a_sandbox_book_trades_through_the_resolved_venue_under_a_real_clearance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The property this whole ticket exists for, stated positively.

    With ``venue_mode='sandbox'`` the production book path must (1) take its broker from
    the switch, (2) ask for it WITHOUT local positions, (3) mint a REAL ``BootClearance``
    against that broker — no exemption, and (4) actually send the order there. The
    pre-qs-e1nu.8 code failed all of them silently: it filled on an in-process
    ``PaperBroker`` and reported success.

    (2) is here because review's mutation found the gap: the "never seed a real venue with
    local positions" rule was tested only at the FACTORY, never at the call site. Adding
    ``positions=snap_positions`` to the non-paper branch left the whole suite green,
    because a stub that swallows ``**kw`` sees nothing.

    **Two days, not one**, and that is the whole point of the shape: on day 1
    ``snap_positions`` is ``None``, so a call-site mutation passes ``positions=None`` and
    an argument assertion on day 1 alone stays green too (verified — the first attempt at
    this test did exactly that). Only day 2, resuming from a persisted snapshot, has a
    non-empty ``snap_positions`` for the mutation to leak. At runtime that day fails closed
    (the factory raises), but the assertion has to exist here or nothing pins the call site
    at all.
    """
    import quant.scheduler.flows.daily as daily_mod

    venue = _RecordingVenue(cash=100_000.0)
    clearances: list[BootClearance] = []
    resolve_kwargs: list[dict[str, Any]] = []
    monkeypatch.setattr(
        broker_factory,
        "_settings",
        lambda: Settings(venue_mode="sandbox", alpaca_api_key="k", alpaca_api_secret="s"),
    )

    def _resolve(market: str, **kw: Any) -> list[BaseBroker]:
        resolve_kwargs.append({"market": market, **kw})
        return [venue]

    monkeypatch.setattr(daily_mod, "resolve_brokers", _resolve)
    real_gate = daily_mod.require_aligned_boot

    def _spy_gate(*args: Any, **kwargs: Any) -> BootClearance:
        clearance = real_gate(*args, **kwargs)
        clearances.append(clearance)
        return clearance

    monkeypatch.setattr(daily_mod, "require_aligned_boot", _spy_gate)

    spec = _spec()
    result = _run(spec, tmp_path, day=3, mark=100.0)

    assert result.ok is True
    assert result.n_output == 1
    # (1) the order went to the switch's venue, not to some paper broker
    assert [str(o.symbol) for o in venue.received] == [str(AAA)]
    assert result.data["positions"][str(AAA)] == pytest.approx(500.0)
    # (3) a REAL clearance, minted against THAT broker — not the simulated-venue exemption
    (clearance,) = clearances
    assert clearance.reconciled is True
    assert clearance.exemption == ""
    assert clearance.venue.startswith("_RecordingVenue:")
    # (4) the venue's own truth is what got persisted for tomorrow's reconcile
    cash, positions = _snapshot(tmp_path / "trades.db")
    assert positions[str(AAA)] == pytest.approx(500.0)
    assert cash == pytest.approx(50_000.0)

    # Day 2 — the run that HAS a snapshot, i.e. the only one where a call-site
    # `positions=snap_positions` mutation has anything to leak.
    day2 = _run(spec, tmp_path, day=4, mark=100.0)
    assert day2.ok is True

    # (2) on EVERY resolve, the venue was asked for WITHOUT local positions — checked on
    # the ARGUMENTS, because a stub that only returns a broker cannot see what it was
    # asked for, and checked on day 2 because day 1's snap_positions is None regardless.
    assert len(resolve_kwargs) == 2
    for asked in resolve_kwargs:
        assert asked["market"] == "us.stock"
        assert asked["mode"] == "sandbox"
        assert asked.get("positions") is None
    # the snapshot day 2 resumed from really was non-empty — without this the loop above
    # could be vacuously satisfied by a book that never held anything.
    assert _snapshot(tmp_path / "trades.db")[1][str(AAA)] == pytest.approx(500.0)


def test_a_rejected_demo_venue_still_reaches_the_alert_stream(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review of #655: the demo's venue refusal escaped ``daily_flow`` as an exception, so
    it was the ONE outcome in this flow that never reached ``publish_routine_alerts`` —
    the exact anti-pattern this PR's changelog rejects for the book path. Reported now,
    same as a boot HALT, and it joins the flow-level summary like any trading failure."""
    import quant.scheduler.flows.daily as daily_mod
    from quant.scheduler.flows.daily import daily_flow

    alert_path = tmp_path / "routine_alerts.jsonl"
    monkeypatch.setattr(daily_mod, "resolve_brokers", lambda market, **kw: [_NotPaper()])
    monkeypatch.setattr(daily_mod, "fetch", lambda symbols, **kw: [AAA])
    monkeypatch.setattr(daily_mod, "generate_signals", lambda parsed, **kw: {str(AAA): 1})

    out = daily_flow(["us.stock.AAA"], sma_demo=True, run_patrol=False, alert_path=alert_path)

    signals = next(r for r in out if r.name == "signals")
    assert signals.ok is False
    assert signals.n_output == 0
    assert signals.data["venue"] == "rejected"
    # it is a TRADING failure, so the flow-level red light fires too
    summary = next(r for r in out if r.name == "flow-summary")
    assert summary.data["halted"] == ["signals"]
    # and it is durable, not just a return value
    assert '"signals"' in alert_path.read_text()
