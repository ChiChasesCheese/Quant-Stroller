"""End-to-end dry-run demonstrating Protections halting trading during a drawdown.

Replays the same offline ``LiveEngine`` loop as ``research/live_engine_dryrun.py``
(monthly causal cross-sectional momentum over the committed ``market_data/`` baseline),
but runs it TWICE over identical data:

  * Baseline  — no protections (``locked=None`` every tick).
  * Protected — a ``ProtectionManager`` with a ``MaxDrawdownStop`` (global halt when
    book drawdown over a trailing window breaches a limit) and a ``StoplossGuard``
    (global halt after too many losing trades close in a window). On each tick we
    feed the manager the equity-so-far plus that day's closed trades, ask it for the
    locked symbols, and pass them into ``engine.tick(..., locked=...)`` so new/
    increasing exposure is forbidden while exits stay allowed.

Closed trades are detected by tracking position quantities between ticks: when a
symbol's qty collapses to ~0 (full exit) we record a ``ClosedTrade`` with realized
pnl approximated from average entry vs the exit mark.

The headline is whether protections reduce max drawdown — they may also cut return,
which is the expected trade-off and is reported honestly either way.

Fully OFFLINE: reads the committed daily baseline via ``CsvBarStore`` + ``load_bars``;
never hits the network.

Run:
    uv run --extra dev --extra backtest --extra app python research/protections_dryrun.py
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.data.ingest import load_bars
from quant.data.storage.csv_store import CsvBarStore
from quant.execution.boot_reconcile import BootClearance
from quant.execution.engine import LiveEngine
from quant.execution.protections import (
    ClosedTrade,
    MaxDrawdownStop,
    ProtectionContext,
    ProtectionManager,
    StoplossGuard,
)
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter

# ~12 liquid large-caps, all present in the committed baseline.
TICKERS = ["AAPL", "MSFT", "JPM", "XOM", "JNJ", "PG", "KO", "HD", "CVX", "UNH", "WMT", "CAT"]
# Span a real drawdown period: the 2020 COVID crash and the 2022 bear market.
START = datetime(2018, 1, 1, tzinfo=UTC)
END = datetime(2022, 12, 31, tzinfo=UTC)

INITIAL_CASH = 1_000_000.0
GROSS_TARGET = 0.90  # leave a cash buffer; never fully invested
MOMENTUM_LOOKBACK = 126  # ~6 trading months
MIN_TRADE_NOTIONAL = 500.0  # rebalance band: skip tiny weight drift


_CLEARANCE = BootClearance.for_simulated_venue(
    "hermetic: in-process PaperBroker, no external venue that could have drifted"
)


def build_close_panel() -> pd.DataFrame:
    """Load the baseline closes offline into a dates x tickers panel on common days."""
    store = CsvBarStore()
    series: dict[str, pd.Series] = {}
    skipped: list[str] = []
    for code in TICKERS:
        sym = Symbol.parse(f"us.stock.{code}")
        df = load_bars(sym, START, END, store=store)
        if df.empty:
            skipped.append(code)
            continue
        series[code] = df.set_index("ts")["close"].sort_index()
    if skipped:
        print(f"Skipped (no offline data): {', '.join(skipped)}")
    return pd.DataFrame(series).dropna(how="any")


def target_weights_for(panel: pd.DataFrame, asof: pd.Timestamp) -> dict[Symbol, float]:
    """Causal cross-sectional momentum: equal-weight the top half by trailing return.

    Uses only closes up to and including ``asof``; weights sum to GROSS_TARGET.
    """
    hist = panel.loc[:asof]
    if len(hist) <= MOMENTUM_LOOKBACK:
        return {}
    window = hist.iloc[-(MOMENTUM_LOOKBACK + 1) :]
    momentum = window.iloc[-1] / window.iloc[0] - 1.0
    ranked = momentum.sort_values(ascending=False)
    n_long = max(1, len(ranked) // 2)
    winners = list(ranked.index[:n_long])
    w = GROSS_TARGET / len(winners)
    return {Symbol.parse(f"us.stock.{code}"): w for code in winners}


def detect_closed_trades(
    prev: dict[str, tuple[float, float]],
    router: BrokerRouter,
    marks_by_key: dict[str, float],
    now: datetime,
) -> list[ClosedTrade]:
    """Record a ClosedTrade for any symbol whose long position fully exited this tick.

    ``prev`` maps symbol-string -> (qty, avg_price) snapshotted before the tick.
    A symbol held last tick but no longer held (qty -> ~0) is treated as closed;
    realized pnl is approximated as (exit_mark - avg_entry) * qty_closed.
    """
    now_keys = {str(p.symbol) for p in router.positions()}
    closed: list[ClosedTrade] = []
    for key, (qty, avg_price) in prev.items():
        if key in now_keys or abs(qty) < 1e-12:
            continue
        exit_mark = marks_by_key.get(key, avg_price)
        pnl = (exit_mark - avg_price) * qty  # long-only book; qty > 0
        closed.append(ClosedTrade(symbol=key, pnl=float(pnl), close_time=now))
    return closed


def run_simulation(panel: pd.DataFrame, *, manager: ProtectionManager | None) -> dict[str, object]:
    """Run the day-by-day LiveEngine loop once. With ``manager``, apply protections."""
    dates = list(panel.index)
    universe = [f"us.stock.{c}" for c in panel.columns]

    broker = PaperBroker(initial_cash=INITIAL_CASH, slippage_bps=2.0)
    router = BrokerRouter([broker])
    risk = RiskManager(max_position_pct=0.20, max_gross_exposure=0.95)
    engine = LiveEngine(router, risk, min_trade_notional=MIN_TRADE_NOTIONAL, clearance=_CLEARANCE)

    target_weights: dict[Symbol, float] = {}
    last_rebal_month: tuple[int, int] | None = None
    closed_trades: list[ClosedTrade] = []
    equity_records: list[tuple[pd.Timestamp, float]] = []

    n_ticks = 0
    locked_ticks = 0
    blocked_entries = 0

    for asof in dates:
        month_key = (asof.year, asof.month)
        if month_key != last_rebal_month:
            new_targets = target_weights_for(panel, asof)
            if new_targets:
                target_weights = new_targets
            last_rebal_month = month_key

        row = panel.loc[asof]
        held_codes = {p.symbol.code for p in router.positions()}
        target_codes = {s.code for s in target_weights}
        marks = {
            Symbol.parse(f"us.stock.{code}"): float(row[code])
            for code in held_codes | target_codes
            if code in row.index
        }
        marks_by_key = {str(s): px for s, px in marks.items()}

        now_dt = asof.to_pydatetime()

        locked: set[str] | None = None
        if manager is not None:
            equity_so_far = pd.Series(
                [e for _, e in equity_records],
                index=[d for d, _ in equity_records],
                name="equity",
            )
            manager.update(
                ProtectionContext(
                    now=now_dt,
                    equity=equity_so_far if not equity_so_far.empty else None,
                    closed_trades=closed_trades,
                )
            )
            locked = manager.locked_symbols(universe, now_dt)
            if locked:
                locked_ticks += 1

        # Snapshot positions before the tick so we can detect closures after it.
        prev_positions = {str(p.symbol): (p.qty, p.avg_price) for p in router.positions()}

        result = engine.tick(marks, target_weights, locked=locked)
        n_ticks += 1
        blocked_entries += len(result.locked)

        closed_trades.extend(detect_closed_trades(prev_positions, router, marks_by_key, now_dt))

        equity_records.append((asof, router.account().equity))

    equity = pd.Series(
        [e for _, e in equity_records], index=[d for d, _ in equity_records], name="equity"
    )
    metrics = compute_metrics(equity)
    return {
        "equity": equity,
        "metrics": metrics,
        "n_ticks": n_ticks,
        "locked_ticks": locked_ticks,
        "blocked_entries": blocked_entries,
        "n_closed_trades": len(closed_trades),
    }


def main() -> None:
    panel = build_close_panel()
    if panel.empty:
        raise SystemExit("No offline data loaded; cannot run simulation.")
    dates = list(panel.index)
    print(
        f"Loaded {panel.shape[1]} tickers x {panel.shape[0]} common trading days "
        f"({dates[0].date()} -> {dates[-1].date()})"
    )

    baseline = run_simulation(panel, manager=None)

    # Tight-ish thresholds so the demo actually exercises the feature over this window.
    manager = ProtectionManager(
        [
            MaxDrawdownStop(
                max_drawdown=0.12, lookback=timedelta(days=60), lock=timedelta(days=20)
            ),
            StoplossGuard(window=timedelta(days=10), max_losses=3, lock=timedelta(days=10)),
        ]
    )
    protected = run_simulation(panel, manager=manager)

    bm = baseline["metrics"]
    pm = protected["metrics"]
    be = baseline["equity"]
    pe = protected["equity"]

    print()
    print("=== Protections dry-run: Baseline vs Protected ===")
    header = f"{'metric':<22}{'baseline':>18}{'protected':>18}"
    print(header)
    print("-" * len(header))
    print(f"{'final equity':<22}{be.iloc[-1]:>18,.2f}{pe.iloc[-1]:>18,.2f}")
    print(f"{'total return':<22}{bm.total_return:>17.2%}{'':>1}{pm.total_return:>17.2%}")
    print(f"{'realized Sharpe':<22}{bm.sharpe:>18.2f}{pm.sharpe:>18.2f}")
    print(f"{'max drawdown':<22}{bm.max_drawdown:>17.2%}{'':>1}{pm.max_drawdown:>17.2%}")

    print()
    print("Protected-run protection activity:")
    print(f"  trading days (ticks):  {protected['n_ticks']}")
    print(f"  locked ticks:          {protected['locked_ticks']}")
    print(f"  blocked entries:       {protected['blocked_entries']}")
    print(f"  closed trades seen:    {protected['n_closed_trades']}")

    dd_delta = pm.max_drawdown - bm.max_drawdown  # both negative; positive => shallower
    print()
    if dd_delta > 0:
        print(
            f"Protections REDUCED max drawdown by {dd_delta:.2%} "
            f"({bm.max_drawdown:.2%} -> {pm.max_drawdown:.2%}), "
            f"with total return {bm.total_return:.2%} -> {pm.total_return:.2%}."
        )
    else:
        print(
            f"Protections did not reduce max drawdown this run "
            f"({bm.max_drawdown:.2%} -> {pm.max_drawdown:.2%}); "
            f"total return {bm.total_return:.2%} -> {pm.total_return:.2%}."
        )


if __name__ == "__main__":
    main()
