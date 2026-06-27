"""Backtest GridStrategy on SOL/USDT. Prints parameter comparison + buy-and-hold baseline.

uv run python scripts/grid_bt.py
"""

from __future__ import annotations

import pandas as pd

from quant.backtest.grid_engine import GridEngine
from quant.backtest.metrics import compute_metrics
from quant.core.symbols import Symbol
from quant.data.storage.duckdb_store import DuckDBStore
from quant.strategy.grid import GridStrategy


def load_bars() -> pd.DataFrame:
    sym = Symbol.parse("crypto.spot.SOL/USDT")
    with DuckDBStore() as store:
        return store.read_bars(sym, "1d")


def buy_and_hold(bars: pd.DataFrame, init_cash: float) -> dict[str, float]:
    price = bars.set_index("ts")["close"].astype(float)
    shares = init_cash / price.iloc[0]
    equity = shares * price
    return compute_metrics(equity, periods_per_year=365).summary()


def fmt(m: dict[str, float]) -> str:
    return (
        f"total_return={m['total_return']: .4f}  "
        f"cagr={m['cagr']: .4f}  "
        f"sharpe={m['sharpe']: .3f}  "
        f"sortino={m['sortino']: .3f}  "
        f"max_dd={m['max_drawdown']: .4f}  "
        f"calmar={m['calmar']: .3f}"
    )


def main() -> None:
    bars = load_bars()
    if bars.empty:
        raise SystemExit(
            "No data — run `quant ingest -s crypto.spot.SOL/USDT --start 2021-01-01` first."
        )

    print(
        f"Dataset: SOL/USDT daily, {len(bars)} bars "
        f"from {bars['ts'].iloc[0].date()} to {bars['ts'].iloc[-1].date()}"
    )
    print(
        f"Price range: ${bars['close'].min():.2f} — ${bars['close'].max():.2f}  "
        f"(current ${bars['close'].iloc[-1]:.2f})"
    )
    print()

    init_cash = 10_000.0
    fees_bps = 10.0  # taker 10bps per config/markets/crypto_spot.yaml
    eng = GridEngine(init_cash=init_cash, fees_bps=fees_bps)

    variants: list[tuple[str, GridStrategy]] = [
        (
            "Grid 20  [20, 250]  + EMA200 filter",
            GridStrategy(lower=20, upper=250, num_grids=20, trend_filter=True, trend_period=200),
        ),
        (
            "Grid 20  [20, 250]  pure (no filter)",
            GridStrategy(lower=20, upper=250, num_grids=20, trend_filter=False),
        ),
        (
            "Grid 40  [10, 300]  + EMA100 filter (wider, denser)",
            GridStrategy(lower=10, upper=300, num_grids=40, trend_filter=True, trend_period=100),
        ),
        (
            "Grid 10  [30, 200]  + EMA200 filter (narrow, sparse)",
            GridStrategy(lower=30, upper=200, num_grids=10, trend_filter=True, trend_period=200),
        ),
    ]

    print(f"{'Variant':50s}  Result")
    print("-" * 160)
    for label, strat in variants:
        res = eng.run(bars, strat, periods_per_year=365)
        print(f"{label:50s}  {fmt(res.summary())}")

    print("-" * 160)
    bh = buy_and_hold(bars, init_cash)
    print(f"{'Buy and hold (baseline)':50s}  {fmt(bh)}")


if __name__ == "__main__":
    main()
