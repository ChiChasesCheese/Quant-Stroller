"""Golden master for the ``strategy -> execution -> broker`` seam (qs-e1nu.20).

The existing coverage of this path is either unit-scoped (``tests/execution/*`` each pin
one gate) or compositional (``test_live_dry_run_e2e.py`` proves a single tick closes the
loop). Neither pins what a *replay* produces: how many orders a strategy actually sends
through the risk gate and the rebalance band, at what sizes, and where the account ends
up. Those are exactly the numbers that move when someone edits order sizing, the
affordability trim, the band, or the fee path — and the compositional tests keep passing
while they move.

    quant.strategy.sma_crossover.SmaCrossover   (bars -> Signal)
      -> quant.strategy.adapter.position_from_signal   (Signal -> 0/1 held position)
      -> quant.execution.engine.LiveEngine.tick        (position -> orders, via RiskManager)
      -> quant.broker.paper.PaperBroker                (orders -> fills, cash, positions)

Determinism is not free here, and three of the four knobs are non-obvious:

* ``now=`` must be passed to every tick. Otherwise ``FillTCA.ts`` becomes wall-clock and
  ``RiskManager``'s rate window is measured against real time.
* ``fee_bps=0.0`` must be explicit. Left as ``None`` the engine resolves the fee from
  ``config/markets/us_stock.yaml`` (2.8 bps today), which silently couples this digest to
  market config — a measured 190 -> 206 order-count shift.
* ``slippage_bps=0.0`` on the broker, mirroring ``tests/execution/test_live_engine.py``.
* Order ``id`` (``uuid4``) and ``created_at`` (wall clock) are never digested. Only
  venue-meaningful fields are: date, side, qty, status, fill price.

``min_trade_notional=2000.0`` is the rebalance band and the single biggest lever on this
digest (measured: 0.0 -> 449 orders, 500.0 -> 190, 2000.0 -> 25). It is pinned high enough
that the golden reads as a book's worth of decisions rather than daily churn.

Regolding ritual matches ``test_strategy_golden_e2e.py``: a red waypoint after an
intentional change is a feature. Update GOLDEN in the SAME PR and explain the shift.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pandas as pd

from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore
from quant.execution.boot_reconcile import BootClearance
from quant.execution.engine import LiveEngine
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter
from quant.strategy.adapter import position_from_signal
from quant.strategy.sma_crossover import SmaCrossover

FIXTURE_ROOT = Path(__file__).resolve().parents[1] / "fixtures" / "golden_store"
SPY = Symbol.parse("us.stock.SPY")
REPLAY_START = pd.Timestamp("2022-01-01", tz="UTC")

INITIAL_CASH = 100_000.0
TARGET_WEIGHT = 0.5  # stays under max_position_pct and clear of the BUY cash-headroom trim
MIN_TRADE_NOTIONAL = 2_000.0

REGOLD = (
    "\nIntentional change to the strategy->execution->broker seam? Update GOLDEN in this "
    "same PR and explain the shift in the commit message. Never loosen a digest to pass CI."
)


def _digest(obj: pd.DataFrame | pd.Series) -> str:
    frame = obj.to_frame() if isinstance(obj, pd.Series) else obj
    hashed = pd.util.hash_pandas_object(frame.round(8).fillna(0.0), index=True)
    return hashlib.sha256(hashed.to_numpy().tobytes()).hexdigest()[:16]


def _bars() -> pd.DataFrame:
    bars = CsvBarStore(root=FIXTURE_ROOT).read_bars(SPY, "1d")
    return bars[bars["ts"] >= REPLAY_START].reset_index(drop=True)


def _engine() -> tuple[LiveEngine, PaperBroker]:
    """Direct construction, not ``build_broker_router``.

    The factory reads ``Settings`` (env / ``.env``), which would make this golden
    environment-sensitive. Constructing PaperBroker directly keeps it hermetic.

    The clearance is the named exemption rather than a real reconcile (qs-e1nu.8): the
    venue is an in-process ``PaperBroker`` built two lines above the engine, so "drifted
    since our last run" is not a statement that can be true about it.
    """
    broker = PaperBroker(initial_cash=INITIAL_CASH, slippage_bps=0.0)
    engine = LiveEngine(
        BrokerRouter([broker]),
        RiskManager(max_position_pct=0.5, max_gross_exposure=1.0),
        min_trade_notional=MIN_TRADE_NOTIONAL,
        clearance=BootClearance.for_simulated_venue(
            "golden seam replay: in-process PaperBroker, no external venue to drift"
        ),
    )
    return engine, broker


def _replay() -> tuple[pd.DataFrame, pd.Series, PaperBroker]:
    """Run the whole seam once; return (orders, equity curve, broker) for pinning."""
    bars = _bars()
    position = position_from_signal(SmaCrossover(20, 50).signals(bars))
    engine, broker = _engine()

    rows: list[dict[str, object]] = []
    equity: list[float] = []
    for ts, price, weight in zip(bars["ts"], bars["close"], position.to_numpy(), strict=True):
        res = engine.tick(
            {SPY: float(price)},
            {SPY: TARGET_WEIGHT * float(weight)},
            now=ts.to_pydatetime(),  # pins FillTCA.ts + RiskManager's rate window
            fee_bps=0.0,  # else the fee comes from market yaml, coupling this digest
        )
        equity.append(float(res.equity))
        rows.extend(
            {
                "date": str(ts.date()),
                "side": order.side.value,
                "qty": float(order.qty),
                "status": order.status.value,
                "fill": float(order.avg_fill_price or 0.0),
            }
            for order in res.submitted
        )

    orders = pd.DataFrame(rows, columns=["date", "side", "qty", "status", "fill"])
    return orders, pd.Series(equity, index=bars["ts"], name="equity"), broker


GOLDEN = {
    # --- input layer (SPY 2022-01-03 .. 2025-12-31, 1003 bars) ---
    "input/bars": "15b4dfc2baefc1b4",
    # --- strategy layer: the 20/50 crossover flips 19 times, in-market 63.8% of bars ---
    "strategy/position": "c6881cb861d2449b",
    "strategy/flips": 19,
    # --- execution layer: 19 flips become 25 orders (11 buy / 14 sell) after the risk
    # gate and the 2000.0 rebalance band; first 2022-04-04 buy 109 @ 456.80, last
    # 2025-10-28 sell 3 @ 687.06 ---
    "exec/n_orders": 25,
    "exec/orders": "30d8de6d04987275",
    "exec/equity_tail": "8cdd669bfabaad50",
    # --- broker layer: where the account ended up ---
    "broker/final_cash": 54139.507507,
    "broker/final_equity": 106647.346191,
    "broker/final_qty": 77.0,
}


def test_fixture_frozen() -> None:
    """The *input* moved — distinct from the logic moving."""
    assert _digest(_bars().set_index("ts")) == GOLDEN["input/bars"], (
        "golden_store SPY bars changed" + REGOLD
    )


def test_strategy_layer_digest() -> None:
    position = position_from_signal(SmaCrossover(20, 50).signals(_bars()))
    assert _digest(position) == GOLDEN["strategy/position"], "SmaCrossover moved" + REGOLD
    flips = int((position.diff().fillna(0.0) != 0).sum())
    assert flips == GOLDEN["strategy/flips"], "crossover flip count moved" + REGOLD


def test_strategy_position_is_a_held_zero_one_book() -> None:
    """Guards the digest: an always-flat or always-long position would still hash."""
    position = position_from_signal(SmaCrossover(20, 50).signals(_bars()))
    assert set(position.unique()) <= {0.0, 1.0}
    assert 0.0 < position.mean() < 1.0, "position is degenerate (always in or always out)"


def test_execution_layer_digest() -> None:
    orders, equity, _ = _replay()
    assert len(orders) == GOLDEN["exec/n_orders"], "order count moved" + REGOLD
    assert _digest(orders) == GOLDEN["exec/orders"], "order stream moved" + REGOLD
    assert _digest(equity.tail(20)) == GOLDEN["exec/equity_tail"], "equity moved" + REGOLD


def test_every_order_filled_on_the_paper_venue() -> None:
    """Guards the digests: a stream of rejects would hash just as stably as fills."""
    orders, _, _ = _replay()
    assert not orders.empty
    assert set(orders["status"]) == {"filled"}, (
        f"paper venue did not fill everything: {orders['status'].value_counts().to_dict()}"
    )
    assert set(orders["side"]) == {"buy", "sell"}, "seam only ever traded one direction"
    assert (orders["fill"] > 0).all()


def test_broker_layer_digest() -> None:
    _, _, broker = _replay()
    account = broker.account()
    positions = {str(p.symbol): p for p in broker.positions()}

    assert round(account.cash, 6) == GOLDEN["broker/final_cash"], "final cash moved" + REGOLD
    assert round(account.equity, 6) == GOLDEN["broker/final_equity"], "final equity moved" + REGOLD
    assert round(positions[str(SPY)].qty, 6) == GOLDEN["broker/final_qty"], (
        "final position moved" + REGOLD
    )


def test_replay_is_reproducible() -> None:
    """The seam must not depend on wall clock, uuid, or dict ordering.

    Pinned digests would still pass on a nondeterministic pipeline if the golden happened
    to be regenerated from the same run. Two independent replays in one process is the
    cheap check that they cannot be.
    """
    first_orders, first_equity, _ = _replay()
    second_orders, second_equity, _ = _replay()
    pd.testing.assert_frame_equal(first_orders, second_orders)
    pd.testing.assert_series_equal(first_equity, second_equity)


def test_no_golden_is_a_placeholder() -> None:
    placeholders = sorted(k for k, v in GOLDEN.items() if v == "TBD")
    assert not placeholders, f"unfilled golden digests: {placeholders}"
