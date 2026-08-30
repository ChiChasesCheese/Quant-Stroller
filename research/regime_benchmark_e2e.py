"""E2E: experiment OOS returns → regime breakdown + benchmark-relative analysis.

Closes the loop opened by exposing `ExperimentResult.detail["oos_returns"]`: run a
cross-sectional momentum signal through the gated `run_experiment`, then analyze its
ACTUAL out-of-sample gated returns with `backtest.regime` (crisis windows) and
`backtest.benchmark` (alpha/beta/IR vs SPY). This is the validation-methodology's
regime + benchmark requirement, applied to a real gated strategy rather than a
hand-rolled return series.

    uv run python research/regime_benchmark_e2e.py
"""

from __future__ import annotations

import pandas as pd

from quant.backtest.benchmark import relative_summary
from quant.backtest.regime import regime_breakdown
from quant.core.symbols import Symbol
from quant.data.provision import baseline_close_panel, resolve_baseline_root
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

STORE = CsvBarStore(root=resolve_baseline_root())


def _close(names: list[str]) -> pd.DataFrame:
    cols = {}
    for t in names:
        df = STORE.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if not df.empty:
            cols[t] = df.set_index("ts")["close"]
    return pd.DataFrame(cols).sort_index()


def momentum(bundle: dict[str, pd.DataFrame], *, frac: float = 0.25) -> pd.DataFrame:
    c = bundle["close"]
    score = c.shift(21) / c.shift(252) - 1.0
    k = max(2, int(score.notna().any().sum() * frac))
    top = (score.rank(axis=1, ascending=False) <= k).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= k).astype(float)
    return (top / k - bot / k).where(score.notna().any(axis=1), 0.0).fillna(0.0)


def main() -> None:
    # qs-q3dn: 手抄的读盘循环换成单一取数入口。旧目录 market_data/us/stock 于
    # 2026-07-11 退役,列出来的 90 个名字与 config/baseline_universe.yaml 逐字一致,
    # 所以这次替换是**等价**的,不是换了个宇宙。
    names = list(baseline_close_panel().columns)
    close = _close(names)
    res = run_experiment(
        momentum,
        {"close": close},
        family="xs_momentum",
        lookback=252,
        holding=21,
        n_trials=1,
        ledger_root=LedgerRoot.canonical(),
        exp_id="e2e_regime_benchmark",
    )
    oos = res.detail["oos_returns"]
    print(f"[verdict] {res.verdict}  OOS Sharpe {res.sharpe:+.2f}  ({len(oos)} OOS days)\n")

    print("[regime breakdown of the gated OOS returns]")
    print(regime_breakdown(oos).to_string())

    spy = STORE.read_bars(Symbol(market="us", kind="stock", code="SPY"), "1d")
    if not spy.empty:
        bench = spy.set_index("ts")["close"].pct_change(fill_method=None)
        rel = relative_summary(oos, bench)
        print("\n[benchmark-relative vs SPY]")
        for k, v in rel.items():
            print(f"  {k:18} {v:+.4f}")


if __name__ == "__main__":
    main()
