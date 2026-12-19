"""The venue_mode switch cannot be reached on the production book path -- plus four reviewed
residual items on the execution surface (qs-e1nu.8).

**File name**: the mechanical mapping of ticket id ``qs-e1nu.8`` through
``quant.probes.probe_path`` would give a dotted ``test_qs_e1nu.8.py`` -- pytest cannot collect
that (a module name cannot contain a dot). We follow the in-repo convention of
``test_qs_e1nu_1.py`` and use underscores; this ticket is type=task and not governed by the bug
gate of ``test_every_bug_claim_has_a_probe``, so the naming divergence has no side effect.

--------------------------------------------------------------------------------
Claims (re-verified when the ticket was filed, main @ 0a0dbb4f, #649 already merged)
--------------------------------------------------------------------------------

**(a) The only venue switch of ADR-0008 is unreachable on the only production book routine.**
``scheduler/flows/daily._run_book_path`` -- the whole substance of ``daily_flow(book=...)`` --
unconditionally builds ``PaperBroker(...)`` (:1072/:1076). The only place ``resolve_brokers`` is
touched in this module is ``book_engine`` (:499), and its only caller ``rebalance_book`` takes
that branch only when ``broker is None`` (:603) -- ``_run_book_path`` always passes down the
``PaperBroker`` it built itself, so that branch never executes in production.
``place_book_orders`` (:714) raises ``TypeError`` outright for a non-``PaperBroker``, pinning this
path to paper. Consequence: an operator who sets ``VENUE_MODE`` to ``sandbox``/``live`` gets a
**simulated fill that reads as a complete success** -- not a refusal, not an alert, but a fake
ok=True.

**(b1) BootClearance is not bound to the router it cleared, and has no freshness.** (handed over
from #649 re-review F4) ``cleared_at`` is read by nobody; ``venue_snapshot`` carries no venue
identity at all. "It was right for a different venue" and "it was right a few hours ago" can both
be constructed. And ``dataclasses.replace`` can upgrade a named exemption into a forged real
clearance (``_seal`` is carried over as-is) -- the boot_reconcile module docstring itself says
this is a hole left to qs-e1nu.8: "the natural qs-e1nu.8 spelling ``assert clearance.reconciled``
in front of a live venue turns it into a real bypass". This ticket is precisely about writing
that reader.

**(b2) The two definitions of "open order" are asymmetric.** (handed over from #649 re-review F5)
``TradeDB.open_orders()`` returns everything non-terminal (including ``SUBMITTED``) and **does
not filter by book**; ``PaperBroker.open_orders()`` returns only ``OPEN``. Yet the ABC docstring
of ``BaseBroker.open_orders`` itself says "resting / **in-flight** orders — the set startup
boot-reconcile diffs against the local TradeDB" -- PaperBroker is the odd one out. It does not
blow up today only because the production book path uses MARKET (filled directly, a terminal
state) and ``record`` writes only ``orders``, not ``order_lifecycle``; from the day we add
``ExecutionPolicy`` (LIMIT/post_only) or two books share one ``trade_db_path``, every tick is a
false HALT.

**(c) On a HALT day the flow status still reads green.** The HALT of ``daily_flow`` lands only on
the single ``book-rebalance`` ``RoutineResult``; whoever is on duty looking at the flow level
sees no red at all.

**(d) The heartbeat bypasses ProtectionManager.** ``execution/heartbeat.py:47`` calls
``engine.tick`` directly; papertrack (``track.py:206``) and the daily path both go through
``protected_tick``. The same engine loses a layer of protection by switching the driver.

**(e) ``BrokerRouter.account()`` silently adds across currencies.** ``router.py:107-118``
``eq += a.equity`` with ``ccy = a.currency`` last-writer-wins -- a USD account + a JPY account
yield an ``Account`` whose value is a numeric sum and whose currency is random.
``LiveEngine.tick`` uses it to compute target notionals, and ``RiskManager`` uses it to compute
exposure percentages.

--------------------------------------------------------------------------------
Probe shape
--------------------------------------------------------------------------------

Every claim comes with a positive control: **give it a known defect, does it fire**. Zero network,
zero real venue -- the ``venue_mode='sandbox'`` one uses the existing hard gate "no key configured
=> ``LiveBrokerConfigError``" as its detector, so it tests "does this path actually ask
venue_mode", not whether the exchange can be reached.

**Fixed**: all nine claims turned green (the red version is in the first commit of this ticket)
and ``xfail(strict=True)`` was removed -- they are permanent regression guards from now on. The
**spec** of the behaviour lives in ``tests/scheduler/test_daily_venue_mode.py`` (venue switch +
paper bit-unchanged + HALT visibility), ``tests/execution/test_boot_reconcile.py`` (the three
``require_reconciled`` refusals), ``tests/execution/test_live_heartbeat.py`` (heartbeat
protection), ``tests/execution/test_broker_router_kill.py`` (account aggregation),
``tests/broker/test_broker_paper.py`` (open-order definition) and
``tests/execution/test_trade_db.py`` (book filtering); this file is only responsible for pinning
that **the claims themselves** no longer hold.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from quant.broker.base import BaseBroker
from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderStatus, OrderType, Position
from quant.execution import boot_reconcile
from quant.execution.boot_reconcile import (
    BootClearance,
    reconcile_boot_router,
    require_aligned_boot,
)
from quant.execution.engine import LiveEngine
from quant.execution.heartbeat import LiveHeartbeat
from quant.execution.protections import (
    MaxDrawdownStop,
    ProtectionContext,
    ProtectionManager,
    protected_tick,
)
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter
from quant.execution.trade_db import TradeDB
from quant.papertrack import BookSpec, Schedule

AAA = Symbol.parse("us.stock.AAA")


def _spec(**overrides: Any) -> BookSpec:
    kwargs: dict[str, Any] = dict(
        name="qs_e1nu_8_probe",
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


def _run_book(tmp_path: Path, **overrides: Any) -> Any:
    """One tick of the production book path, with explicit marks/weights => fully offline (touches
    no DuckDB/network), but assembly, risk control, ``LiveEngine.tick`` and the ``TradeDB`` write
    are all the production code."""
    from quant.scheduler.flows.daily import _run_book_path

    kwargs: dict[str, Any] = dict(
        cash=100_000.0,
        marks={"us.stock.AAA": 100.0},
        target_weights={"AAA": 0.50},
        panel=None,
        asof=None,
        mark_field="close",
        now=datetime(2024, 6, 3, 16, 0, tzinfo=UTC),
        fetch_lookback_days=5,
        trade_db_path=tmp_path / "trades.db",
        fill_log_path=tmp_path / "fills.csv",
    )
    kwargs.update(overrides)
    return _run_book_path(_spec(), **kwargs)


@pytest.fixture
def sandbox_venue_mode(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """``venue_mode='sandbox'`` with **no** Alpaca key -- the hard gate that ``resolve_brokers``
    already has (``LiveBrokerConfigError``) is used here as the detector: any path that really
    asks venue_mode must refuse in this environment, and cannot fill quietly.

    What is injected is an **explicitly constructed** ``Settings``, not ``monkeypatch.setenv`` +
    ``cache_clear``: ``Settings`` reads the repo-root ``.env``, and on a dev machine there is
    often a real Alpaca key there -- an approach that deletes environment variables is red on CI
    and green locally (measured), which is a probe that lies.
    """
    from quant.config import Settings
    from quant.execution import broker_factory

    cfg = Settings(venue_mode="sandbox", alpaca_api_key="", alpaca_api_secret="")
    monkeypatch.setattr(broker_factory, "_settings", lambda: cfg)
    yield


class _MarkerPaper(PaperBroker):
    """An identifiable ``PaperBroker`` subclass -- it turns "does this path use the broker the
    factory gave it, or one it newed up itself" into an assertable fact instead of an impression
    gained from reading code."""

    name = "marker-paper"


class _CurrencyBroker(BaseBroker):
    """A minimal broker that answers only ``account()``: the currency is a constructor argument."""

    supported_markets = ("us.stock",)

    def __init__(self, name: str, *, cash: float, currency: str) -> None:
        self.name = name
        self._cash = cash
        self._currency = currency

    def submit(self, order: Order) -> Order:  # pragma: no cover - this probe places no orders
        raise NotImplementedError

    def cancel(self, order_id: str) -> None:  # pragma: no cover
        raise NotImplementedError

    def positions(self) -> list[Position]:
        return []

    def account(self) -> Account:
        return Account(cash=self._cash, equity=self._cash, currency=self._currency, positions=[])


# ------------------------------------------------------------------ (a) venue_mode


def test_the_production_book_path_takes_its_broker_from_the_venue_switch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Measures "whose broker this path ends up using", not "a function exists".

    Swap ``resolve_brokers`` for a stand-in that returns an identifiable ``PaperBroker`` subclass:
    if the production path really goes through the venue switch, the fill happens on the stand-in;
    if it does ``PaperBroker(...)`` itself, the stand-in is never touched -- and the tick still
    "succeeds", which is exactly the shape of the defect.
    """
    import quant.scheduler.flows.daily as daily_mod

    built: list[_MarkerPaper] = []

    def _fake_resolve(market: str, **kwargs: Any) -> list[BaseBroker]:
        broker = _MarkerPaper(
            initial_cash=float(kwargs.get("initial_cash", 100_000.0)),
            slippage_bps=float(kwargs.get("slippage_bps", 0.0)),
        )
        built.append(broker)
        return [broker]

    monkeypatch.setattr(daily_mod, "resolve_brokers", _fake_resolve)
    result = _run_book(tmp_path)

    assert result.ok, (
        "precondition: this path must run through, otherwise the assertions below are tautologies"
    )
    assert built, (
        "qs-e1nu.8: the production book path never asked the venue switch -- "
        "it newed up its own broker"
    )
    assert built[0].positions(), (
        "qs-e1nu.8: the factory's broker was built but nobody filled on it -- "
        "the switch is wired but not into place"
    )


def test_a_sandbox_venue_mode_can_never_quietly_fill_on_an_in_process_paper_broker(
    tmp_path: Path, sandbox_venue_mode: None
) -> None:
    """The operator sets ``VENUE_MODE`` to ``sandbox`` without configuring a key -- the only
    acceptable outcome is a refusal.

    "Filled 1 order, ok=True, actually an in-memory simulation" is the worst outcome: harder to
    notice than a crash.
    """
    from quant.execution.broker_factory import LiveBrokerConfigError

    try:
        result = _run_book(tmp_path)
    except LiveBrokerConfigError:
        return  # refused -- this is the desired behaviour

    assert not result.ok, (
        f"qs-e1nu.8: venue_mode=sandbox with no key, yet the production book path reports success "
        f"(ok={result.ok} submitted={result.n_output}) -- "
        "the fill happened on the in-memory PaperBroker"
    )
    assert result.n_output == 0


def test_the_venue_switch_itself_really_rejects_a_keyless_sandbox_positive_control(
    sandbox_venue_mode: None,
) -> None:
    """Control: the detector (the key hard gate of ``resolve_brokers``) **does fire** in this
    environment.

    Without this, the green above might just be because sandbox can in fact build a broker.
    """
    from quant.execution.broker_factory import LiveBrokerConfigError, resolve_brokers, venue_mode

    assert venue_mode() == "sandbox"
    with pytest.raises(LiveBrokerConfigError):
        resolve_brokers("us.stock")


def test_the_book_path_really_fills_in_paper_mode_positive_control(tmp_path: Path) -> None:
    """Control, pinning the **position**: under the default (paper) this path really does assemble
    the engine and fill.

    If it returned early with these inputs (warm-up / empty panel), the "no fill" above would
    become a tautology -- a probe that never had the power to answer correctly (the lesson of
    qs-ge8a).
    """
    result = _run_book(tmp_path)

    assert result.ok
    assert result.n_output >= 1


# ------------------------------------------------------- (b1) clearance identity/freshness/nonce


def test_a_replaced_exemption_cannot_pass_for_a_real_reconcile() -> None:
    """The hole the boot_reconcile module docstring itself recorded; this ticket's turn to close
    it.

    ``replace`` carries the real ``_seal`` over as-is, so an exemption that never asked the venue
    could once be rewritten into ``reconciled is True`` -- the import-linter contract and the AST
    gate cannot see it (the seal is never imported).

    Both ways of closing it count as compliant: refuse at the point of minting (``replace``
    raises), or read it back as not "reconciled". It is written as try/except because **both**
    close the hole, and nailing the probe to one of them would turn it into a restatement of an
    implementation detail instead of a test of the claim.
    """
    try:
        forged = replace(
            BootClearance.for_simulated_venue("probe: in-process PaperBroker"),
            venue_snapshot=boot_reconcile.BootReconcileResult(
                aligned=True,
                drift=boot_reconcile.ReconcileDrift(),
                venue_positions=[],
                venue_open_orders=[],
            ),
            exemption="",
        )
    except Exception:
        return  # the forgery is refused at the minting point -- this is the desired behaviour

    assert forged.reconciled is False, (
        "qs-e1nu.8: dataclasses.replace produced a clearance claiming to have reconciled"
    )


def test_a_clearance_is_bound_to_the_router_it_cleared_and_to_when(tmp_path: Path) -> None:
    """ "It was right for a different venue" and "it was right a few hours ago" must both fail.

    It needs an entry point that **reads** it -- when the ticket was filed nothing in all of
    ``src`` read ``.reconciled`` / ``.cleared_at`` / the venue identity, so this claim is also
    "this reader does not exist".
    """
    reader = getattr(boot_reconcile, "require_reconciled", None)
    assert reader is not None, (
        "qs-e1nu.8: no reader validates the clearance -- nobody looks at cleared_at, "
        "the venue identity is not recorded at all"
    )

    cleared_router = BrokerRouter([PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)])
    other_router = BrokerRouter([PaperBroker(initial_cash=50_000.0, slippage_bps=0.0)])
    clearance = require_aligned_boot(cleared_router, TradeDB(tmp_path / "probe.db"))

    reader(clearance, cleared_router)  # the same router: must pass

    with pytest.raises(Exception):  # noqa: B017 - the exception type is defined by the fixer
        reader(clearance, other_router)

    with pytest.raises(Exception):  # noqa: B017
        reader(
            clearance,
            cleared_router,
            now=datetime.now(tz=UTC) + timedelta(days=30),
        )


def test_the_mint_seal_still_blocks_a_hand_built_clearance_positive_control() -> None:
    """Control: the minting gate of ``BootClearance`` itself works -- the two reds above are not
    because this class is a dead letter."""
    with pytest.raises(TypeError, match="minted only by require_aligned_boot"):
        BootClearance(
            venue_snapshot=None,
            cleared_at=datetime.now(tz=UTC),
            exemption="I promise I reconciled",
            _seal=object(),  # type: ignore[arg-type]
        )


# ---------------------------------------------------- (b2) aligning the "open order" definition


def _limit_order(client_id: str) -> Order:
    return Order(
        client_id=client_id,
        symbol=AAA,
        side=OrderSide.BUY,
        type=OrderType.LIMIT,
        qty=10.0,
        limit_price=90.0,
        status=OrderStatus.PENDING,
    )


def test_an_unacked_order_the_paper_venue_is_holding_is_not_drift(tmp_path: Path) -> None:
    """The executable form of the asymmetry between the two "open order" definitions.

    The same LIMIT order: the paper venue has it (``SUBMITTED``, awaiting ack), and the local
    ``TradeDB`` has it too. Both sides know it, so ``aligned`` must be true. Today the venue side
    reports only ``OPEN`` => the local one is judged ``missing_venue_orders`` ("the venue filled or
    cancelled it, the local copy is stale") -- a drift conjured out of nothing; its direction is
    fail-closed and not dangerous, but it would make this book HALT on every tick.
    """
    broker = PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)
    broker.set_mark(AAA, 100.0)
    submitted = broker.submit(_limit_order("c1"))
    assert (
        submitted.status is OrderStatus.SUBMITTED
    )  # precondition: it really sits in the un-acked state

    db = TradeDB(tmp_path / "trades.db")
    db.record_submit(submitted)

    result = reconcile_boot_router(BrokerRouter([broker]), db)

    assert result.aligned, (
        f"qs-e1nu.8: the venue plainly has this order, yet it was judged a drift -- "
        f"{result.drift.summary()}"
    )


def test_two_books_sharing_one_trade_db_do_not_report_each_other_as_drift(
    tmp_path: Path,
) -> None:
    """qs-offm gave a ``book`` column but no read-side filter: with two books sharing one sqlite,
    A's in-flight orders look to B like drift of the "local has it, the venue does not" kind."""
    db = TradeDB(tmp_path / "shared.db")
    db.record_submit(_limit_order("a1"), book="book_a")
    db.record_submit(_limit_order("b1"), book="book_b")
    db.record_submit(_limit_order("legacy"))  # no owner: reconciliation must still see it

    mine = db.open_orders(book="book_b")

    keys = {o.client_id for o in mine}
    assert keys == {"b1", "legacy"}, (
        f"qs-e1nu.8: the book filter did not take effect (got {sorted(keys)}) -- "
        "NULL-owner rows must stay, other books' rows must be filtered out"
    )


def test_the_local_side_really_sees_an_in_flight_order_positive_control(tmp_path: Path) -> None:
    """Control: ``TradeDB.open_orders`` **does** report an in-flight order -- the two reds above
    are not because the local side is empty."""
    db = TradeDB(tmp_path / "trades.db")
    db.record_submit(_limit_order("c1"))

    assert [o.client_id for o in db.open_orders()] == ["c1"]


def test_a_genuinely_orphaned_local_order_is_still_drift_positive_control(tmp_path: Path) -> None:
    """Control, holding the **direction** of the gate: a local in-flight order the venue does not
    have must still count as drift.

    If the "un-acked does not count as drift" above is over-fixed (say, dropping SUBMITTED from
    the local side altogether), this goes red immediately -- that is the truly dangerous direction.
    """
    broker = PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)
    db = TradeDB(tmp_path / "trades.db")
    db.record_submit(_limit_order("ghost"))

    result = reconcile_boot_router(BrokerRouter([broker]), db)

    assert not result.aligned
    assert [o.client_id for o in result.drift.missing_venue_orders] == ["ghost"]


# ------------------------------------------------------------------ (c) HALT visibility


def test_a_halted_day_raises_a_flow_level_signal(tmp_path: Path) -> None:
    """Whoever is on duty looking at the flow level must be able to see that this book did not
    trade today.

    Construction: day1 fills normally; then stuff into ``TradeDB`` an in-flight order this book
    never sent (which is exactly why ``TradeDB.open_orders`` exists); day2 must HALT -- and the
    HALT must produce a flow-level failure signal **in addition to** ``book-rebalance``.
    """
    from quant.scheduler.flows.daily import daily_flow

    db_path = tmp_path / "halt.db"
    spec = _spec()
    common: dict[str, Any] = dict(
        book=spec,
        marks={"us.stock.AAA": 100.0},
        target_weights={"AAA": 0.5},
        cash=100_000.0,
        run_patrol=False,
        trade_db_path=db_path,
        alert_path=tmp_path / "alerts.jsonl",
    )

    day1 = daily_flow(now=datetime(2024, 6, 3, 16, 0, tzinfo=UTC), **common)
    assert next(r for r in day1 if r.name == "book-rebalance").ok is True

    TradeDB(db_path).record_submit(_limit_order("ghost-1"))

    day2 = daily_flow(now=datetime(2024, 6, 4, 16, 0, tzinfo=UTC), **common)
    assert (
        next(r for r in day2 if r.name == "book-rebalance").ok is False
    )  # precond.: it really HALTed

    flow_level = [r for r in day2 if r.name not in {"book-rebalance", "signals"} and not r.ok]
    assert flow_level, (
        "qs-e1nu.8: this book sent not one order today, yet the flow level shows no red -- "
        "whoever is on duty would miss it"
    )


# ------------------------------------------------------------------ (d) heartbeat protection


def test_the_heartbeat_honours_the_protection_manager(tmp_path: Path) -> None:
    """The same engine + the same scenario that locks must lock just the same when driven by the
    heartbeat."""
    broker = PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)
    engine = LiveEngine(
        BrokerRouter([broker]),
        RiskManager(max_position_pct=0.95, max_gross_exposure=1.0),
        min_trade_notional=0.0,
        clearance=BootClearance.for_simulated_venue("probe: in-process PaperBroker"),
    )
    db = TradeDB(tmp_path / "trades.db")
    # Realized, real drawdown history (since qs-84th, TradeDB is its home).
    for day, equity in ((3, 100_000.0), (4, 110_000.0), (5, 80_000.0)):
        db.save_equity_point(datetime(2024, 6, day, 16, 0, tzinfo=UTC), equity)

    hb = LiveHeartbeat(engine, db, protections=_drawdown_manager())
    result = hb.run_once(
        {AAA: 100.0},
        {AAA: 0.50},
        now=datetime(2024, 6, 6, 16, 0, tzinfo=UTC),
        fee_bps=0.0,
    )

    assert result.submitted == [], (
        "qs-e1nu.8: drawdown breached the limit, yet the heartbeat still opened new positions"
    )
    assert str(AAA) in result.locked


def _drawdown_manager() -> ProtectionManager:
    return ProtectionManager(
        [MaxDrawdownStop(max_drawdown=0.05, lookback=timedelta(days=30), lock=timedelta(days=3))]
    )


def test_that_same_scenario_really_locks_under_protected_tick_positive_control() -> None:
    """Control: this scenario **does** lock under ``protected_tick`` -- the red above is not
    because the scenario does not hold."""
    broker = PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)
    engine = LiveEngine(
        BrokerRouter([broker]),
        RiskManager(max_position_pct=0.95, max_gross_exposure=1.0),
        min_trade_notional=0.0,
        clearance=BootClearance.for_simulated_venue("probe: in-process PaperBroker"),
    )
    now = datetime(2024, 6, 6, 16, 0, tzinfo=UTC)
    equity = pd.Series(
        [100_000.0, 110_000.0, 80_000.0],
        index=pd.to_datetime(["2024-06-03", "2024-06-04", "2024-06-05"], utc=True),
        name="equity",
    )

    result = protected_tick(
        engine,
        _drawdown_manager(),
        marks={AAA: 100.0},
        target_weights={AAA: 0.50},
        ctx=ProtectionContext(now=now, equity=equity),
        now=now,
        fee_bps=0.0,
    )

    assert result.submitted == []
    assert str(AAA) in result.locked


def test_the_heartbeat_without_protections_still_trades_positive_control(tmp_path: Path) -> None:
    """Control, pinning the **position**: with no manager given the heartbeat fills as usual --
    the "no order placed" above is not because the heartbeat never places orders anyway."""
    broker = PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)
    engine = LiveEngine(
        BrokerRouter([broker]),
        RiskManager(max_position_pct=0.95, max_gross_exposure=1.0),
        min_trade_notional=0.0,
        clearance=BootClearance.for_simulated_venue("probe: in-process PaperBroker"),
    )
    hb = LiveHeartbeat(engine, TradeDB(tmp_path / "trades.db"))

    result = hb.run_once({AAA: 100.0}, {AAA: 0.50}, fee_bps=0.0)

    assert len(result.submitted) == 1


# ------------------------------------------------------- (e) cross-currency account aggregation


def test_mixing_currencies_in_one_router_is_refused_not_silently_summed() -> None:
    """USD 100k + JPY 100k != 200k anything.

    ``LiveEngine.tick`` uses ``account().equity`` to compute each target's notional, and
    ``RiskManager`` uses it to compute exposure percentages -- an equity that adds yen as dollars
    would pollute both. With no FX rate source, no number should be given; an explicit refusal is
    the only honest answer.
    """
    router = BrokerRouter(
        [
            _CurrencyBroker("usd-venue", cash=100_000.0, currency="USD"),
            _CurrencyBroker("jpy-venue", cash=100_000.0, currency="JPY"),
        ]
    )

    with pytest.raises(Exception):  # noqa: B017 - the exception type is defined by the fixer
        router.account()


def test_same_currency_aggregation_still_sums_positive_control() -> None:
    """Control: same-currency aggregation must stay as it was -- the fix must not kill
    multi-venue aggregation itself."""
    router = BrokerRouter(
        [
            _CurrencyBroker("a", cash=60_000.0, currency="USD"),
            _CurrencyBroker("b", cash=40_000.0, currency="USD"),
        ]
    )

    acct = router.account()

    assert acct.equity == pytest.approx(100_000.0)
    assert acct.cash == pytest.approx(100_000.0)
    assert acct.currency == "USD"


def test_the_currency_broker_stub_really_reports_its_currency_positive_control() -> None:
    """Control: the stand-in broker really does report different currencies -- otherwise the red
    above only means the stand-in was written wrong."""
    assert _CurrencyBroker("j", cash=1.0, currency="JPY").account().currency == "JPY"
