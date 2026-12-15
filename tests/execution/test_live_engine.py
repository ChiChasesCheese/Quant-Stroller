from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderType
from quant.execution.boot_reconcile import BootClearance
from quant.execution.engine import LiveEngine, TickResult, decision_client_id
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter

AAPL = Symbol.parse("us.stock.AAPL")
MSFT = Symbol.parse("us.stock.MSFT")


_CLEARANCE = BootClearance.for_simulated_venue(
    "hermetic: in-process PaperBroker, no external venue that could have drifted"
)


def _engine(
    *,
    cash: float = 100_000.0,
    max_position_pct: float = 0.25,
    min_trade_notional: float = 0.0,
    max_orders_per_window: int | None = None,
    rate_window_sec: float = 60.0,
) -> tuple[LiveEngine, PaperBroker]:
    broker = PaperBroker(initial_cash=cash, slippage_bps=0.0)  # zero slippage = deterministic
    router = BrokerRouter([broker])
    risk = RiskManager(
        max_position_pct=max_position_pct,
        max_gross_exposure=2.0,
        max_orders_per_window=max_orders_per_window,
        rate_window_sec=rate_window_sec,
    )
    engine = LiveEngine(router, risk, min_trade_notional=min_trade_notional, clearance=_CLEARANCE)
    return engine, broker


def test_tick_opens_target_weight_position() -> None:
    engine, broker = _engine()
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.10})

    assert isinstance(res, TickResult)
    assert res.equity == 100_000.0
    assert len(res.submitted) == 1
    o = res.submitted[0]
    assert o.side == OrderSide.BUY
    # 0.10 * 100k / 100 = 100 shares
    assert o.qty == 100.0
    pos = {str(p.symbol): p.qty for p in broker.positions()}
    assert pos[str(AAPL)] == 100.0


def test_tick_rebalances_existing_position_down() -> None:
    # fee_bps=0.0 (frictionless): isolate rebalance-sizing mechanics from cost drag —
    # the prior tick's cost would otherwise shrink equity and shift the second
    # target's rounded share count (see test_tick_charges_measured_cost_on_fill for
    # the cost-accounting assertion itself).
    engine, broker = _engine()
    engine.tick({AAPL: 100.0}, {AAPL: 0.10}, fee_bps=0.0)  # 100 shares
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.05}, fee_bps=0.0)  # target 50 shares -> sell 50

    assert len(res.submitted) == 1
    o = res.submitted[0]
    assert o.side == OrderSide.SELL
    assert o.qty == 50.0
    pos = {str(p.symbol): p.qty for p in broker.positions()}
    assert pos[str(AAPL)] == 50.0


def test_tick_liquidates_symbol_dropped_from_target() -> None:
    engine, broker = _engine()
    engine.tick({AAPL: 100.0}, {AAPL: 0.10})  # 100 shares
    res = engine.tick({AAPL: 100.0}, {})  # no target -> liquidate

    assert len(res.submitted) == 1
    assert res.submitted[0].side == OrderSide.SELL
    assert res.submitted[0].qty == 100.0
    assert broker.positions() == []


def test_risk_block_prevents_submit() -> None:
    engine, broker = _engine(max_position_pct=0.10)
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.50})  # 50% > 10% cap

    assert res.submitted == []
    assert len(res.blocked) == 1
    _order, reason = res.blocked[0]
    assert "notional" in reason
    assert broker.positions() == []


def test_tick_passes_fixed_now_to_risk_rate_throttle() -> None:
    engine, broker = _engine(max_orders_per_window=1)
    t0 = datetime(2000, 1, 3, 9, 30, tzinfo=UTC)
    seed = Order(
        client_id="seed",
        symbol=AAPL,
        side=OrderSide.BUY,
        type=OrderType.MARKET,
        qty=1.0,
    )
    assert engine.risk.check(seed, Account(cash=100_000.0, equity=100_000.0), 100.0, now=t0).ok

    res = engine.tick({AAPL: 100.0}, {AAPL: 0.01}, now=t0 + timedelta(seconds=30))

    assert res.submitted == []
    assert len(res.blocked) == 1
    _order, reason = res.blocked[0]
    assert "rate" in reason
    assert broker.positions() == []


def test_rebalance_band_skips_small_delta() -> None:
    engine, broker = _engine(min_trade_notional=2_000.0)
    engine.tick({AAPL: 100.0}, {AAPL: 0.10})  # 100 shares
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.099})  # target 99 -> delta 1 share = $100 < band

    assert res.submitted == []
    assert str(AAPL) in res.skipped
    pos = {str(p.symbol): p.qty for p in broker.positions()}
    assert pos[str(AAPL)] == 100.0


def test_zero_target_with_no_position_is_noop() -> None:
    engine, broker = _engine()
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.0})
    assert res.submitted == []
    assert broker.positions() == []


def test_multi_symbol_tick_is_deterministically_ordered() -> None:
    engine, _broker = _engine()
    res = engine.tick({AAPL: 100.0, MSFT: 200.0}, {AAPL: 0.10, MSFT: 0.10})
    # both opened; order list sorted by symbol string for stable replay
    syms = [str(o.symbol) for o in res.submitted]
    assert syms == sorted(syms)
    assert len(res.submitted) == 2


def test_skips_symbol_without_a_mark() -> None:
    engine, _broker = _engine()
    # target references MSFT but no mark provided and no held position -> cannot value -> skip
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.10, MSFT: 0.10})
    assert len(res.submitted) == 1
    assert str(MSFT) in res.skipped


def test_locked_symbol_blocks_new_entry() -> None:
    engine, broker = _engine()
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.10}, locked={str(AAPL)})
    assert res.submitted == []
    assert str(AAPL) in res.locked
    assert broker.positions() == []


def test_locked_symbol_still_allows_reduction_and_exit() -> None:
    engine, broker = _engine()
    engine.tick({AAPL: 100.0}, {AAPL: 0.10})  # open 100 shares (not locked yet)
    # now locked: a reduction to 0.05 is still allowed (exit path), not blocked
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.05}, locked={str(AAPL)})
    assert len(res.submitted) == 1
    assert res.submitted[0].side == OrderSide.SELL
    assert str(AAPL) not in res.locked
    # and a full liquidation is allowed too
    res2 = engine.tick({AAPL: 100.0}, {}, locked={str(AAPL)})
    assert len(res2.submitted) == 1
    assert broker.positions() == []


def test_locked_symbol_cannot_increase_existing_position() -> None:
    engine, _broker = _engine()
    engine.tick({AAPL: 100.0}, {AAPL: 0.10})  # 100 shares
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.20}, locked={str(AAPL)})  # would add -> blocked
    assert res.submitted == []
    assert str(AAPL) in res.locked


def test_tick_optional_taker_policy_plans_market() -> None:
    """ExecutionPolicy seam: taker style still submits MARKET (legacy-compatible)."""
    from quant.execution.policy import ExecutionPolicy

    broker = PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)
    router = BrokerRouter([broker])
    risk = RiskManager(max_position_pct=0.25, max_gross_exposure=2.0)
    engine = LiveEngine(router, risk, policy=ExecutionPolicy(style="taker"), clearance=_CLEARANCE)
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.10})
    assert len(res.submitted) == 1
    assert res.submitted[0].type == OrderType.MARKET
    assert res.submitted[0].qty == 100.0
    # qs-lop three-price contract must survive the policy path: decision price
    # stamped on the planned order, so the TCA fill is still produced.
    assert res.submitted[0].decision_price == pytest.approx(100.0)
    assert len(res.fills) == 1
    assert res.fills[0].decision_price == pytest.approx(100.0)


CN_STOCK = Symbol.parse("cn.stock.000001")


def test_tick_rounds_target_to_a_board_lot_for_cn_stock() -> None:
    """qs-6b3: cn.stock lot_size=100 — a raw 137-share target must round down to 100,
    never left as a naked odd lot the live path forgot to enforce."""
    broker = PaperBroker(initial_cash=1_000_000.0, slippage_bps=0.0)
    router = BrokerRouter([broker])
    risk = RiskManager(max_position_pct=1.0, max_gross_exposure=2.0)
    engine = LiveEngine(router, risk, min_trade_notional=0.0, clearance=_CLEARANCE)

    # weight * equity / mark = 0.137 * 1_000_000 / 10.0 = 13_700 shares raw ->
    # truncated to a multiple of the 100-share board lot -> 13_700 is already a
    # multiple of 100, so pick a weight that ISN'T: 0.1371 -> 13_710 -> 13_700.
    res = engine.tick({CN_STOCK: 10.0}, {CN_STOCK: 0.1371})
    assert len(res.submitted) == 1
    o = res.submitted[0]
    assert o.qty == pytest.approx(13_700.0)  # rounded DOWN to the nearest 100-lot
    pos = {str(p.symbol): p.qty for p in broker.positions()}
    assert pos[str(CN_STOCK)] == pytest.approx(13_700.0)


def test_tick_lot_rounding_is_a_noop_for_us_stock_lot_one() -> None:
    """us.stock lot_size=1 — plain whole-share rounding, no behavior change vs before."""
    engine, _broker = _engine()
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.10})
    assert res.submitted[0].qty == pytest.approx(100.0)


def test_tick_charges_measured_cost_on_fill() -> None:
    """qs-6b3: the live path must deduct the SAME cost the research gate charges
    (quant.core.cost_model.cost_profile), not zero — the propshop cost/lot rule
    CLAUDE.md says must never be waived for small capital."""
    from quant.core.cost_model import cost_profile

    engine, broker = _engine(cash=100_000.0)
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.10})
    assert len(res.submitted) == 1
    notional = 100.0 * 100.0  # 100 shares @ $100
    bps = cost_profile("us.stock").scenario("central").effective_total_bps(notional)
    expected_fee = notional * bps / 1e4
    assert bps > 0  # sanity: us.stock central cost is not zero
    expected_cash = 100_000.0 - notional - expected_fee
    assert broker.account().cash == pytest.approx(expected_cash)


def test_tick_explicit_fee_bps_zero_is_frictionless_by_choice() -> None:
    """The only way to get zero cost is an explicit, visible override — never the
    silent default (opt-out-proof: qs-6b3 design bar)."""
    engine, broker = _engine(cash=100_000.0)
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.10}, fee_bps=0.0)
    assert len(res.submitted) == 1
    assert broker.account().cash == pytest.approx(100_000.0 - 100.0 * 100.0)


def test_tick_maker_policy_plans_limit_in_flight() -> None:
    """Maker policy → LIMIT enters SUBMITTED (qs-8ps in-flight); no silent fill,
    decision price still stamped for TCA when it eventually fills."""
    from quant.core.types import OrderStatus
    from quant.execution.policy import ExecutionPolicy

    broker = PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)
    router = BrokerRouter([broker])
    risk = RiskManager(max_position_pct=0.25, max_gross_exposure=2.0)
    engine = LiveEngine(
        router, risk, policy=ExecutionPolicy(style="post_only"), clearance=_CLEARANCE
    )
    res = engine.tick({AAPL: 100.0}, {AAPL: 0.10})
    assert len(res.submitted) == 1
    o = res.submitted[0]
    assert o.type == OrderType.LIMIT
    assert o.post_only is True
    assert o.status == OrderStatus.SUBMITTED  # awaiting ack; caller owns acknowledge
    assert o.decision_price == pytest.approx(100.0)
    assert res.fills == []  # honest: no fill claimed while in-flight


def test_no_dry_run_flag_the_broker_behind_the_router_is_the_only_seam() -> None:
    """qs-v7m0: ``LiveEngine`` has exactly ONE paper↔live seam — which broker the
    router resolves to (``broker_factory.resolve_brokers`` / ``venue_mode``, ADR-0008).

    A ``dry_run=`` constructor flag was a second, *silent* seam: ``tick()`` never
    read it, so every caller that passed ``dry_run=True`` meaning "plan but do not
    really trade" was submitting for real. It is gone; passing it must now fail
    loudly rather than lie quietly.

    The two real ways to make a tick submit nothing are asserted below so the
    deleted flag is not mistaken for a lost capability.
    """
    broker = PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)
    router = BrokerRouter([broker])
    risk = RiskManager(max_position_pct=0.25, max_gross_exposure=2.0)

    with pytest.raises(TypeError):
        LiveEngine(router, risk, dry_run=True, clearance=_CLEARANCE)  # type: ignore[call-arg]

    # A default-constructed engine really trades — what "dry_run=True" never prevented.
    engine = LiveEngine(router, risk, clearance=_CLEARANCE)
    assert engine.tick({AAPL: 100.0}, {AAPL: 0.10}).submitted

    # Suppression is spelled by the risk gate (halt), not by an engine flag …
    halted = LiveEngine(
        router,
        RiskManager(max_position_pct=0.25, max_gross_exposure=2.0),
        clearance=_CLEARANCE,
    )
    halted.risk.halt("kill-switch")
    res = halted.tick({MSFT: 100.0}, {MSFT: 0.10})
    assert not res.submitted
    assert res.blocked  # reported, never silently dropped

    # … and paper-vs-live is spelled by the broker identity behind the router.
    assert isinstance(router.for_symbol(AAPL), PaperBroker)


# --------------------------------------------------------------- per-decision ids (qs-rnyt)
def _scoped_engine(scope: str | None) -> LiveEngine:
    broker = PaperBroker(initial_cash=100_000.0, slippage_bps=0.0)
    risk = RiskManager(max_position_pct=1.0, max_gross_exposure=2.0)
    return LiveEngine(
        BrokerRouter([broker]),
        risk,
        min_trade_notional=0.0,
        clearance=_CLEARANCE,
        client_id_scope=scope,
    )


def test_decision_client_id_is_venue_safe_and_deterministic() -> None:
    cid = decision_client_id("book-20261215", 0, "us.stock.AAPL")
    assert cid == decision_client_id("book-20261215", 0, "us.stock.AAPL")
    assert len(cid) == 25 and cid.isalnum() and cid.startswith("q")
    others = {
        decision_client_id("book-20261216", 0, "us.stock.AAPL"),  # another run
        decision_client_id("book-20261215", 1, "us.stock.AAPL"),  # another tick
        decision_client_id("book-20261215", 0, "us.stock.MSFT"),  # another symbol
    }
    assert cid not in others and len(others) == 3


def test_a_named_scope_rederives_the_same_ids_in_a_fresh_engine() -> None:
    """A re-run of the same decisions (same scope, fresh process) yields the same ids."""
    first = _scoped_engine("book-20261215").tick({AAPL: 100.0, MSFT: 50.0}, {AAPL: 0.1, MSFT: 0.1})
    again = _scoped_engine("book-20261215").tick({AAPL: 100.0, MSFT: 50.0}, {AAPL: 0.1, MSFT: 0.1})
    assert [o.client_id for o in first.submitted] == [o.client_id for o in again.submitted]


def test_unscoped_engines_never_share_ids() -> None:
    a = _scoped_engine(None).tick({AAPL: 100.0}, {AAPL: 0.1})
    b = _scoped_engine(None).tick({AAPL: 100.0}, {AAPL: 0.1})
    assert a.submitted[0].client_id != b.submitted[0].client_id
