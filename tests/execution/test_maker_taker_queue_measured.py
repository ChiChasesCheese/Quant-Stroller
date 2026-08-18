"""qs-yjt6: adjudicate qs-k0v's "post-only saves ~8bps/side" claim.

#417 (qs-k0v) landed ``ExecutionPolicy.savings_bps()`` — a *formula*: taker cost
minus maker cost assuming ``maker_fill_prob=1.0`` (full fill, no chase). #411's
review flagged that ``PaperBroker`` had no queue-position model and no post-only
reject-on-cross, so that 8bps figure was never actually verified against any
simulated fill behavior — it was optimistic by construction.

This module runs a small, fully deterministic and hermetic "backtest": a batch of
post-only resting orders of varying size through ``PaperBroker``'s new queue-ahead
approximation (qs-yjt6), across an identical, fixed volume-per-tick schedule. Some
orders are small enough to drain their queue before ``limit_expire_marks`` and fill
as genuine makers; larger orders do not and get chased to the market (taker) at
expiry — so the *measured* maker-fill probability falls out of the simulation
instead of being assumed. Feeding that measured probability back into the exact
same ``ExecutionPolicy``/``ExecutionModel`` formula qs-k0v used answers the
question honestly: does the 8-10bps claim hold up once fills are no longer 100%
by assumption?
"""

from __future__ import annotations

from quant.backtest.execution import ExecutionModel
from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.core.types import OrderSide, OrderStatus
from quant.execution.policy import ExecutionPolicy

_MARKET = "crypto.perp"
_SYMBOL = Symbol.parse("crypto.perp.BTC/USDT:USDT")

# Deterministic scenario: same-price queue drains at a fixed 3 units/tick; the
# broker rejects-on-cross and only fills once a resting order's queue-ahead
# (qty * queue_ahead_multiple) reaches zero, within a 4-tick expiry after which
# an unfilled order chases to market (taker).
_VOLUME_PER_TICK = 3.0
_EXPIRE_TICKS = 4
_REF_PRICE = 101.0
_REST_OFFSET_BPS = -2.0  # rest 2bps below ref (BUY) -> away from market, not crossing

# Six small orders (qty=9 <= 3*3, drains inside 3 ticks -> genuine maker fill)
# and four large orders (qty=21 > 3*4, never drains in time -> chased to taker).
_MAKER_QTYS = [9.0] * 6
_CHASED_QTYS = [21.0] * 4


def _run_post_only_attempt(qty: float) -> tuple[OrderStatus, int]:
    """Submit one post-only resting BUY of size ``qty``; drive it through the
    fixed volume-per-tick schedule until it fills or expires/chases. Returns the
    terminal status and the number of ticks it took."""
    b = PaperBroker(
        initial_cash=1_000_000.0,
        slippage_bps=0.0,
        queue_ahead_multiple=1.0,
        limit_expire_marks=_EXPIRE_TICKS,
        chase_on_expire=True,
    )
    b.set_mark(_SYMBOL, _REF_PRICE)
    policy = ExecutionPolicy(style="post_only", limit_offset_bps=_REST_OFFSET_BPS)
    intent = policy.plan_order(
        client_id="qty-probe",
        symbol=_SYMBOL,
        side=OrderSide.BUY,
        qty=qty,
        ref_price=_REF_PRICE,
    )
    order = b.submit(intent.to_order())
    assert order.id is not None
    limit_price = order.limit_price
    assert limit_price is not None
    acked = b.acknowledge(order.id)
    assert acked.status == OrderStatus.OPEN  # rests: away from market, not marketable at ack

    for tick in range(1, _EXPIRE_TICKS + 1):
        b.set_mark(_SYMBOL, limit_price, volume=_VOLUME_PER_TICK)
        if acked.status == OrderStatus.FILLED:
            return acked.status, tick
    return acked.status, _EXPIRE_TICKS


def test_post_only_reject_on_cross_before_any_queue_simulation() -> None:
    """Sanity anchor: the reject-on-cross guard fires before the queue model is
    ever consulted (a crossing order never gets a queue position at all)."""
    b = PaperBroker(initial_cash=10_000, slippage_bps=0.0, queue_ahead_multiple=1.0)
    b.set_mark(_SYMBOL, _REF_PRICE)
    policy = ExecutionPolicy(style="post_only", limit_offset_bps=5.0)  # aggressive: crosses
    intent = policy.plan_order(
        client_id="cross-probe", symbol=_SYMBOL, side=OrderSide.BUY, qty=1.0, ref_price=_REF_PRICE
    )
    order = b.submit(intent.to_order())
    assert order.status == OrderStatus.REJECTED


def test_small_orders_drain_queue_and_fill_as_genuine_maker() -> None:
    for qty in _MAKER_QTYS:
        status, ticks = _run_post_only_attempt(qty)
        assert status == OrderStatus.FILLED
        assert ticks < _EXPIRE_TICKS  # filled from the queue draining, not from expiry-chase


def test_large_orders_never_drain_in_time_and_get_chased_to_taker() -> None:
    for qty in _CHASED_QTYS:
        status, ticks = _run_post_only_attempt(qty)
        assert status == OrderStatus.FILLED  # chase_on_expire converts it to a market fill
        assert ticks == _EXPIRE_TICKS  # only fills once expiry chases it — not a queue drain


def test_measured_maker_fill_rate_is_not_the_optimistic_constant_one() -> None:
    """The core of the adjudication: run the whole batch and derive an empirical
    maker-fill probability from PaperBroker's actual (simulated) fill behavior."""
    results = [_run_post_only_attempt(q) for q in (*_MAKER_QTYS, *_CHASED_QTYS)]
    n_total = len(results)
    n_genuine_maker = sum(1 for status, ticks in results if ticks < _EXPIRE_TICKS)
    measured_fill_prob = n_genuine_maker / n_total

    assert n_total == 10
    assert n_genuine_maker == 6
    assert measured_fill_prob == 0.6
    assert measured_fill_prob < 1.0  # qs-k0v's implicit assumption, now falsified by simulation


def test_qs_k0v_eight_bps_claim_is_optimistic_once_fills_are_measured() -> None:
    """Feed the MEASURED fill probability back into the exact formula qs-k0v used
    (``ExecutionPolicy``/``ExecutionModel``) and compare against the assumed-100%
    figure. Both numbers come from the same seam — only the fill-prob input
    differs (assumed vs. measured) — so this is an apples-to-apples adjudication.
    """
    results = [_run_post_only_attempt(q) for q in (*_MAKER_QTYS, *_CHASED_QTYS)]
    measured_fill_prob = sum(1 for _, ticks in results if ticks < _EXPIRE_TICKS) / len(results)

    naive_policy = ExecutionPolicy(style="post_only")  # maker_fill_prob=1.0 default (qs-k0v)
    naive_savings = naive_policy.savings_bps(_MARKET)
    assert naive_savings == 8.0  # the ticket-cited claim, reproduced from the existing seam

    measured_policy = ExecutionPolicy(
        style="post_only", maker_fill_prob=measured_fill_prob, chase_unfilled=True
    )
    measured_savings = measured_policy.savings_bps(_MARKET)

    taker_cost = ExecutionModel.from_market(_MARKET, style="taker").cost_bps()
    assert taker_cost == 10.0  # taker_bps(5) + slippage_bps(5)

    # Verdict: the claim is directionally right (post-only still saves money) but
    # was optimistic in *magnitude* — once queue risk is honestly simulated, the
    # measured saving is meaningfully smaller than the assumed-full-fill figure,
    # while remaining the same order of magnitude (single-digit bps, still >0).
    assert measured_savings == 4.8
    assert 0.0 < measured_savings < naive_savings
    assert 1.0 <= measured_savings <= 10.0  # same order of magnitude as the 8-10bps claim
    # The gap between the two IS the queue-risk cost qs-k0v's PR honestly flagged
    # as unverifiable — now quantified: ~3.2bps of the claimed 8bps was optimism
    # under this (documented, approximate) queue model / scenario.
    assert naive_savings - measured_savings == 3.2
