"""Capstone E2E — the whole mature stack composed end-to-end on real data.

Exercises, in one pipeline: alpha.features (cs_zscore) → model.combine (ic_weight, OOS-
causal) → experiment.search.sweep (disciplined grid, n_trials = grid size) with a
portfolio.construction.vol_target `construct` hook → backtest.report.format_report with
regime + benchmark blocks. Proves every module composes and stays causal through the
gated chokepoint. Also the canonical template for a full research pipeline.

    uv run python research/capstone_e2e.py
"""

from __future__ import annotations

from collections.abc import Callable

import pandas as pd

from quant.alpha.features import cs_zscore
from quant.backtest.report import format_report
from quant.core.symbols import Symbol
from quant.data.provision import baseline_close_panel, resolve_baseline_root
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import SignalFn, run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.experiment.search import best, sweep
from quant.model.combine import ic_weight
from quant.portfolio.construction import vol_target

STORE = CsvBarStore(root=resolve_baseline_root())
LEDGER = LedgerRoot.canonical()


def _close(names: list[str]) -> pd.DataFrame:
    cols = {}
    for t in names:
        df = STORE.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if not df.empty:
            cols[t] = df.set_index("ts")["close"]
    return pd.DataFrame(cols).sort_index()


def make_signal(*, lookback: int, frac: float) -> SignalFn:
    """A causal signal: z-scored momentum + reversal, IC-weighted combine, dollar-neutral."""

    def sig(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        c = bundle["close"]
        feats = {
            "mom": cs_zscore(c.shift(21) / c.shift(lookback) - 1.0),
            "rev": cs_zscore(-(c / c.shift(5) - 1.0)),
        }
        score = ic_weight(feats, c.pct_change(fill_method=None), window=252)
        k = max(2, int(score.notna().any().sum() * frac))
        top = (score.rank(axis=1, ascending=False) <= k).astype(float)
        bot = (score.rank(axis=1, ascending=True) <= k).astype(float)
        return (top / k - bot / k).where(score.notna().any(axis=1), 0.0).fillna(0.0)

    return sig


def vt_construct(w: pd.DataFrame, b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return vol_target(w, b["close"].pct_change(fill_method=None), target_vol=0.10)


def main() -> None:
    # qs-q3dn: 手抄的读盘循环换成单一取数入口。旧目录 market_data/us/stock 于
    # 2026-07-11 退役,列出来的 90 个名字与 config/baseline_universe.yaml 逐字一致,
    # 所以这次替换是**等价**的,不是换了个宇宙。
    names = list(baseline_close_panel().columns)
    close = _close(names)
    bundle = {"close": close}
    construct: Callable[[pd.DataFrame, dict[str, pd.DataFrame]], pd.DataFrame] = vt_construct

    print("[1] disciplined sweep (features → ic_weight → vol_target construct):")
    results = sweep(
        make_signal,
        bundle,
        grid={"lookback": [189, 252], "frac": [0.2, 0.3]},
        family="capstone",
        lookback=252,
        holding=21,
        ledger_root=LEDGER,
        construct=construct,
    )
    print(results.to_string(index=False))
    top = best(results)
    print(f"\n[2] best survivor: {None if top is None else dict(top[['lookback', 'frac']])}")

    params = (
        {"lookback": int(top["lookback"]), "frac": float(top["frac"])}
        if top is not None
        else {"lookback": 252, "frac": 0.2}  # nothing survived the haircut → inspect the top config
    )
    res = run_experiment(
        make_signal(**params),
        bundle,
        family="capstone_best",
        lookback=252,
        holding=21,
        n_trials=4,
        ledger_root=LEDGER,
        exp_id="capstone_best",
        construct=construct,
    )
    spy = STORE.read_bars(Symbol(market="us", kind="stock", code="SPY"), "1d")
    bench = spy.set_index("ts")["close"].pct_change(fill_method=None) if not spy.empty else None
    print("\n[3] full report on the chosen config:\n")
    print(format_report(res, benchmark=bench))


if __name__ == "__main__":
    main()
