"""Wallets sizing dry-run — capital policy in front of ``LiveEngine``, fully OFFLINE.

We run one monthly cross-sectional momentum strategy over the committed daily
baseline TWICE and compare:

- **Unsized**: raw target weights go straight to ``engine.tick`` (no Wallets).
- **Sized**: weights pass through ``Wallets`` first — drop dust (``min_stake_ratio``),
  cap any single stake (``max_stake_ratio``), keep only the top-N highest-conviction
  names (``max_open_trades``), then scale gross down to ``tradable_balance_ratio``
  so a cash buffer is always held.

The integration point is exactly the documented composition::

    sized = wallets.size_targets(raw_weights, router.account())
    engine.tick(marks, sized)

The headline is the *capital effect*: Wallets caps concurrent positions and keeps a
cash buffer (fewer names, lower gross deployment) versus the unsized run. Any
return / Sharpe / drawdown difference is the honest trade-off, reported as-is.

Fully OFFLINE: reads ``market_data/`` via ``CsvBarStore`` + ``load_bars``; no network.

Run:
    uv run --extra dev --extra backtest --extra app python research/wallets_dryrun.py
"""

from __future__ import annotations

from dataclasses import dataclass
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
from quant.execution.wallets import Wallets

# ~12 liquid large-caps, all present in the committed baseline.
TICKERS = ["AAPL", "MSFT", "JPM", "XOM", "JNJ", "PG", "KO", "HD", "CVX", "UNH", "WMT", "CAT"]
START = datetime(2016, 1, 1, tzinfo=UTC)
END = datetime(2022, 12, 31, tzinfo=UTC)

INITIAL_CASH = 1_000_000.0
GROSS_TARGET = 0.90  # raw signal gross; Wallets later trims this down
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

    Uses only closes up to and including ``asof``; weights sum to GROSS_TARGET. This
    is the *raw* signal — the unsized run uses it verbatim; the sized run feeds it
    through Wallets.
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


@dataclass
class RunStats:
    equity: pd.Series
    avg_positions: float  # avg # open positions per rebalance (post-sizing weights)
    avg_gross: float  # avg sum(|weight|) deployed per rebalance
    avg_cash_buffer_pct: float  # avg free/total after each rebalance tick


def run_sim(panel: pd.DataFrame, wallets: Wallets | None) -> RunStats:
    """Replay the day-by-day LiveEngine loop. If ``wallets`` is given, size targets."""
    dates = list(panel.index)
    broker = PaperBroker(initial_cash=INITIAL_CASH, slippage_bps=2.0)
    router = BrokerRouter([broker])
    # Ceilings sit above any legitimate single/gross target so risk never blocks the
    # demo; the *sizing* (not risk) is what we are showcasing.
    risk = RiskManager(max_position_pct=0.30, max_gross_exposure=1.50)
    engine = LiveEngine(router, risk, min_trade_notional=MIN_TRADE_NOTIONAL, clearance=_CLEARANCE)

    raw_targets: dict[Symbol, float] = {}
    last_rebal_month: tuple[int, int] | None = None

    # Diagnostics gathered on each rebalance month.
    rebal_positions: list[int] = []
    rebal_gross: list[float] = []
    rebal_cash_buffer: list[float] = []
    equity_records: list[tuple[pd.Timestamp, float]] = []

    for asof in dates:
        month_key = (asof.year, asof.month)
        is_rebal = month_key != last_rebal_month
        if is_rebal:
            new_targets = target_weights_for(panel, asof)
            if new_targets:  # keep prior targets until warmup is satisfied
                raw_targets = new_targets
            last_rebal_month = month_key

        # Marks for everything we hold or want.
        row = panel.loc[asof]
        held_codes = {p.symbol.code for p in router.positions()}
        target_codes = {s.code for s in raw_targets}
        marks = {
            Symbol.parse(f"us.stock.{code}"): float(row[code])
            for code in held_codes | target_codes
            if code in row.index
        }

        # Sizing integration point: size the raw weights through the capital policy.
        if wallets is not None:
            effective = wallets.size_targets(raw_targets, router.account())
        else:
            effective = raw_targets

        engine.tick(marks, effective)

        # Record wallet-effect diagnostics on rebalance days (where targets are set).
        if is_rebal and effective:
            rebal_positions.append(len(effective))
            rebal_gross.append(sum(abs(w) for w in effective.values()))
            acct = router.account()
            total = acct.equity or 1.0
            rebal_cash_buffer.append(acct.cash / total)

        equity_records.append((asof, router.account().equity))

    equity = pd.Series(
        [e for _, e in equity_records], index=[d for d, _ in equity_records], name="equity"
    )

    def _avg(xs: list[float]) -> float:
        return sum(xs) / len(xs) if xs else 0.0

    return RunStats(
        equity=equity,
        avg_positions=_avg([float(n) for n in rebal_positions]),
        avg_gross=_avg(rebal_gross),
        avg_cash_buffer_pct=_avg(rebal_cash_buffer),
    )


def main() -> None:
    panel = build_close_panel()
    if panel.empty:
        raise SystemExit("No offline data loaded; cannot run simulation.")
    dates = list(panel.index)
    print(
        f"Loaded {panel.shape[1]} tickers x {panel.shape[0]} common trading days "
        f"({dates[0].date()} -> {dates[-1].date()})"
    )

    # Wallets policy: cap concurrent names, keep a cash buffer, bound single stakes.
    wallets = Wallets(
        tradable_balance_ratio=0.80,
        max_open_trades=5,
        max_stake_ratio=0.20,
        min_stake_ratio=0.02,
    )

    unsized = run_sim(panel, wallets=None)
    sized = run_sim(panel, wallets=wallets)

    m_un = compute_metrics(unsized.equity)
    m_si = compute_metrics(sized.equity)

    def fmt_row(label: str, un: str, si: str) -> str:
        return f"{label:<22}{un:>18}{si:>18}"

    print()
    print("=== Wallets sizing dry-run: UNSIZED vs SIZED ===")
    print(
        f"Wallets(tradable_balance_ratio={wallets.tradable_balance_ratio}, "
        f"max_open_trades={wallets.max_open_trades}, "
        f"max_stake_ratio={wallets.max_stake_ratio}, "
        f"min_stake_ratio={wallets.min_stake_ratio})"
    )
    print()
    print(fmt_row("metric", "UNSIZED", "SIZED"))
    print("-" * 58)
    print(
        fmt_row("final equity", f"{unsized.equity.iloc[-1]:,.2f}", f"{sized.equity.iloc[-1]:,.2f}")
    )
    print(fmt_row("total return", f"{m_un.total_return:+.2%}", f"{m_si.total_return:+.2%}"))
    print(fmt_row("realized Sharpe", f"{m_un.sharpe:.2f}", f"{m_si.sharpe:.2f}"))
    print(fmt_row("max drawdown", f"{m_un.max_drawdown:.2%}", f"{m_si.max_drawdown:.2%}"))

    print()
    print("--- wallet-effect diagnostics (avg per rebalance) ---")
    print(
        fmt_row("avg open positions", f"{unsized.avg_positions:.2f}", f"{sized.avg_positions:.2f}")
    )
    print(fmt_row("avg gross deployment", f"{unsized.avg_gross:.3f}", f"{sized.avg_gross:.3f}"))
    print(
        fmt_row(
            "avg cash buffer %",
            f"{unsized.avg_cash_buffer_pct:.2%}",
            f"{sized.avg_cash_buffer_pct:.2%}",
        )
    )

    print()
    print(
        "Headline: Wallets caps concurrent positions "
        f"({unsized.avg_positions:.1f} -> {sized.avg_positions:.1f}, <= "
        f"{wallets.max_open_trades}) and keeps a cash buffer "
        f"(gross {unsized.avg_gross:.2f} -> {sized.avg_gross:.2f}, <= "
        f"{wallets.tradable_balance_ratio}). Return/Sharpe/drawdown above is the "
        "honest trade-off."
    )


if __name__ == "__main__":
    main()
