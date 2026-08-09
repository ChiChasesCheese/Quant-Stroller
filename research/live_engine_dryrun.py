"""End-to-end dry-run trading simulation driving ``LiveEngine`` over the offline baseline.

This is the cross-sectional analog of replaying freqtrade's ``process()`` loop: we
walk the trading calendar day by day, and on each tick feed the engine that day's
marks plus a desired target weight per symbol. The engine reconciles those targets
against the ``PaperBroker``'s actual positions, sizes each delta off live account
equity, runs the same ``RiskManager`` the production daily flow uses, and submits
through the ``BrokerRouter`` — exactly the path that would run live, only with a
paper broker behind the router.

Fully OFFLINE: it reads the committed daily baseline in ``market_data/`` via
``CsvBarStore`` + ``load_bars`` and never hits the network.

The target rule is a plain causal cross-sectional momentum filter (top half by
trailing 6-month return, equal weight, 90% gross), recomputed monthly. The point is
to demonstrate the engine executing a real strategy end-to-end — orders flowing
through router + risk + broker, positions reconciling, an equity curve emerging —
NOT to find alpha. Any return is fine; correctness and no-lookahead matter.

Run:
    uv run --extra dev --extra backtest --extra app python research/live_engine_dryrun.py
"""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.broker.paper import PaperBroker
from quant.core.symbols import Symbol
from quant.data.ingest import load_bars
from quant.data.storage.csv_store import CsvBarStore
from quant.execution.boot_reconcile import BootClearance
from quant.execution.engine import LiveEngine
from quant.execution.risk import RiskManager
from quant.execution.router import BrokerRouter

# ~12 liquid large-caps, all present in the committed baseline.
TICKERS = ["AAPL", "MSFT", "JPM", "XOM", "JNJ", "PG", "KO", "HD", "CVX", "UNH", "WMT", "CAT"]
START = datetime(2015, 1, 1, tzinfo=UTC)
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
        s = df.set_index("ts")["close"].sort_index()
        series[code] = s
    if skipped:
        print(f"Skipped (no offline data): {', '.join(skipped)}")
    # Align on common trading days; drop any day missing a ticker so marks are complete.
    panel = pd.DataFrame(series).dropna(how="any")
    return panel


def target_weights_for(panel: pd.DataFrame, asof: pd.Timestamp) -> dict[Symbol, float]:
    """Causal cross-sectional momentum: equal-weight the top half by trailing return.

    Uses only closes strictly up to and including ``asof``; weights sum to GROSS_TARGET.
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


def main() -> None:
    panel = build_close_panel()
    if panel.empty:
        raise SystemExit("No offline data loaded; cannot run simulation.")
    dates = list(panel.index)
    print(
        f"Loaded {panel.shape[1]} tickers x {panel.shape[0]} common trading days "
        f"({dates[0].date()} -> {dates[-1].date()})"
    )

    broker = PaperBroker(initial_cash=INITIAL_CASH, slippage_bps=2.0)
    router = BrokerRouter([broker])
    # max_position_pct must exceed a single equal-weight slot (~0.90/6 = 0.15) so the
    # legitimate target sizes are not blocked; gross ceiling sits just above GROSS_TARGET.
    risk = RiskManager(max_position_pct=0.20, max_gross_exposure=0.95)
    engine = LiveEngine(router, risk, min_trade_notional=MIN_TRADE_NOTIONAL, clearance=_CLEARANCE)

    target_weights: dict[Symbol, float] = {}
    last_rebal_month: tuple[int, int] | None = None

    n_ticks = 0
    total_submitted = 0
    total_blocked = 0
    sample_block_reason: str | None = None
    equity_records: list[tuple[pd.Timestamp, float]] = []

    for asof in dates:
        # Rebalance on the first trading day of each calendar month (causal).
        month_key = (asof.year, asof.month)
        if month_key != last_rebal_month:
            new_targets = target_weights_for(panel, asof)
            if new_targets:  # keep prior targets until warmup is satisfied
                target_weights = new_targets
            last_rebal_month = month_key

        # Marks: this day's close for every symbol we hold or target.
        row = panel.loc[asof]
        held_codes = {p.symbol.code for p in router.positions()}
        target_codes = {s.code for s in target_weights}
        marks = {
            Symbol.parse(f"us.stock.{code}"): float(row[code])
            for code in held_codes | target_codes
            if code in row.index
        }

        result = engine.tick(marks, target_weights)
        n_ticks += 1
        total_submitted += len(result.submitted)
        total_blocked += len(result.blocked)
        if sample_block_reason is None and result.blocked:
            sample_block_reason = result.blocked[0][1]

        equity_records.append((asof, router.account().equity))

    equity = pd.Series(
        [e for _, e in equity_records], index=[d for d, _ in equity_records], name="equity"
    )
    metrics = compute_metrics(equity)

    print()
    print("=== LiveEngine dry-run results ===")
    print(f"ticks (trading days):  {n_ticks}")
    print(f"orders submitted:      {total_submitted}")
    print(f"orders blocked:        {total_blocked}")
    if sample_block_reason:
        print(f"  sample block reason: {sample_block_reason}")
    print(f"initial equity:        {INITIAL_CASH:,.2f}")
    print(f"final equity:          {equity.iloc[-1]:,.2f}")
    print(f"total return:          {metrics.total_return:+.2%}")
    print(f"CAGR:                  {metrics.cagr:+.2%}")
    print(f"realized Sharpe:       {metrics.sharpe:.2f}")
    print(f"max drawdown:          {metrics.max_drawdown:.2%}")

    print()
    print("first 3 equity points:")
    for d, e in equity_records[:3]:
        print(f"  {d.date()}  {e:,.2f}")
    print("last 3 equity points:")
    for d, e in equity_records[-3:]:
        print(f"  {d.date()}  {e:,.2f}")


if __name__ == "__main__":
    main()
