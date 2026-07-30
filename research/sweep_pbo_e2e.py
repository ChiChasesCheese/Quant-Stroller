"""Disciplined sweep with BOTH overfitting checks — DSR per run + PBO for the whole grid.

sweep_and_pbo runs the FX value parameter grid through the gated chokepoint (each combo
charged n_trials = grid size in the Deflated Sharpe gate) AND reports the grid's Probability
of Backtest Overfitting (how often the in-sample-best combo reverses out of sample). The two
are complementary: DSR guards the single reported number; PBO audits the search itself.

    uv run python research/sweep_pbo_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd

from quant.backtest.engine import SignalFn
from quant.core.symbols import Symbol
from quant.data.sources.yahoo_chart_src import YahooChartSource
from quant.experiment.ledger import LedgerRoot
from quant.experiment.search import best, sweep_and_pbo

DIRECT = ["EURUSD=X", "GBPUSD=X", "AUDUSD=X", "NZDUSD=X"]
INVERT = ["USDJPY=X", "USDCAD=X", "USDCHF=X", "USDSEK=X", "USDNOK=X"]
START, END = datetime(2003, 1, 1, tzinfo=UTC), datetime(2025, 12, 31, tzinfo=UTC)


def make_fx_value(lookback: int, frac: float) -> SignalFn:
    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        lp = np.log(bundle["close"])
        score = -(lp - lp.rolling(lookback, min_periods=lookback // 3).mean())
        k = max(1, round(bundle["close"].shape[1] * frac))
        top = (score.rank(axis=1, ascending=False) <= k).astype(float)
        bot = (score.rank(axis=1, ascending=True) <= k).astype(float)
        return (top / k - bot / k).where(score.notna().any(axis=1), 0.0).fillna(0.0)

    return signal


def main() -> None:
    src = YahooChartSource()
    cols = {}
    for c in DIRECT + INVERT:
        s = src.fetch_bars(Symbol(market="fx", kind="spot", code=c), START, END).set_index("ts")[
            "close"
        ]
        cols[c] = (1.0 / s) if c in INVERT else s
    px = pd.DataFrame(cols).sort_index()

    frame, report = sweep_and_pbo(
        make_fx_value,
        {"close": px},
        grid={"lookback": [504, 756, 1008], "frac": [0.2, 0.3, 0.4]},
        family="fx_value_sweep",
        lookback=1008,
        holding=21,
        ledger_root=LedgerRoot.canonical(),
        n_splits=12,
    )
    print("[FX value sweep — ranked by Sharpe, each charged n_trials = grid size (9)]")
    print(frame[["lookback", "frac", "sharpe", "verdict", "failing_gate"]].to_string(index=False))
    win = best(frame)
    survivor = (
        "none (nothing cleared the haircut)"
        if win is None
        else f"lookback={win['lookback']} frac={win['frac']}"
    )
    print(f"\n  best() survivor: {survivor}")
    print(
        f"  sweep PBO: {report['pbo']:.2f}  ({report['n_configs']} configs, {report['n_splits']} splits)"
    )
    print("\n  DSR (per-run, n_trials=9) guards the single reported Sharpe; PBO audits whether the")
    print("  grid's in-sample winner persists OOS. Both together = the disciplined hyperopt.")


if __name__ == "__main__":
    main()
