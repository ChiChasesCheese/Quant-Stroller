"""Overnight vs intraday return decomposition — the data dimension we never used.

We only ever traded `close`. But each daily bar splits into two sessions:
  overnight (close[t-1] -> open[t])  and  intraday (open[t] -> close[t]).
Lou-Polk-Skouras (2019) and others document that equities earn essentially ALL their
return OVERNIGHT, while the intraday session is flat-to-negative — and the two have
opposite persistence (overnight momentum, intraday reversal). It's robust and far less
arbitraged than static close-to-close factors. All free: our committed bars are OHLCV.

Part 1 measures the anomaly on an equal-weight basket. Part 2 runs a cross-sectional
overnight-momentum strategy through run_experiment (signal from overnight returns,
positions realised close-to-close, so the gates apply normally).

    uv run python research/overnight_intraday.py
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.core.symbols import Symbol
from quant.data.provision import baseline_close_panel, resolve_baseline_root
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

STORE = CsvBarStore(root=resolve_baseline_root())


def ohlc_panels() -> tuple[pd.DataFrame, pd.DataFrame]:
    # qs-q3dn: 手抄的读盘循环换成单一取数入口。旧目录 market_data/us/stock 于
    # 2026-07-11 退役,列出来的 90 个名字与 config/baseline_universe.yaml 逐字一致,
    # 所以这次替换是**等价**的,不是换了个宇宙。
    names = list(baseline_close_panel().columns)
    opens: dict[str, pd.Series] = {}
    closes: dict[str, pd.Series] = {}
    for t in names:
        df = STORE.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if not df.empty:
            opens[t] = df.set_index("ts")["open"]
            closes[t] = df.set_index("ts")["close"]
    o = pd.DataFrame(opens).sort_index()
    c = pd.DataFrame(closes).sort_index()
    return o, c


def overnight_momentum(
    bundle: dict[str, pd.DataFrame], *, lookback: int = 21, frac: float = 0.3
) -> pd.DataFrame:
    """Dollar-neutral: long names with the strongest trailing OVERNIGHT returns, short
    the weakest (overnight momentum). Realised close-to-close by the harness."""
    on = bundle["overnight"]
    score = on.rolling(lookback).sum()
    k = max(2, int(score.notna().any().sum() * frac))
    top = (score.rank(axis=1, ascending=False) <= k).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= k).astype(float)
    return (top / k - bot / k).where(score.notna().any(axis=1), 0.0).fillna(0.0)


def main() -> None:
    o, c = ohlc_panels()
    overnight = (o / c.shift(1) - 1.0).replace([np.inf, -np.inf], np.nan)
    intraday = (c / o - 1.0).replace([np.inf, -np.inf], np.nan)
    total = c.pct_change(fill_method=None)
    print(f"OHLCV panel: {c.shape} ({c.shape[1]} names)\n")

    # Part 1 — where does the return come from? equal-weight basket, each session.
    print("[Part 1] equal-weight basket, annualized Sharpe by session:")
    for name, r in [
        ("overnight (close->open)", overnight),
        ("intraday (open->close)", intraday),
        ("total (close->close)", total),
    ]:
        bk = r.mean(axis=1).dropna()
        m = compute_metrics((1 + bk).cumprod())
        print(f"  {name:26}  Sharpe {m.sharpe:+.2f}  ann.return {(1 + bk.mean()) ** 252 - 1:+.1%}")

    # Part 2 — cross-sectional overnight momentum through the chokepoint.
    print("\n[Part 2] cross-sectional overnight-momentum via run_experiment:")
    res = run_experiment(
        overnight_momentum,
        {"close": c, "overnight": overnight},
        family="overnight_momentum",
        lookback=21,
        holding=5,
        n_trials=5,
        ledger_root=LedgerRoot.canonical(),
        exp_id="overnight_momentum",
    )
    print(
        f"  [verdict] {res.verdict}  OOS Sharpe {res.sharpe:+.2f}  MaxDD {res.detail['max_dd']:.1%}"
    )
    for g in res.gates:
        print(f"    {g.severity.value.upper():4} {g.name}: {g.message}")


if __name__ == "__main__":
    main()
