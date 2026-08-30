"""E2E production test for the new alpha.features + model.combine + trade metrics.

Builds three causal OHLCV features (overnight momentum, intraday reversal, short-term
reversal) with `alpha.features.cs_zscore`, combines them out-of-sample with
`model.combine.ic_weight`, and runs the result through `run_experiment` on real committed
data. Two things get confirmed end-to-end:
  1. the IC-weighted model is causal — if it leaked, the truncation_invariance gate FAILS;
  2. the new trade-quality metrics populate `ExperimentResult.detail["trades"]`.
Features are rebuilt INSIDE signal_fn from the (possibly truncated) bundle, so the gate
is a real causality test of the whole pipeline.

    uv run python research/model_combine_e2e.py
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.features import cs_zscore
from quant.core.symbols import Symbol
from quant.data.provision import baseline_close_panel, resolve_baseline_root
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.model.combine import ic_weight

STORE = CsvBarStore(root=resolve_baseline_root())


def _panel(field: str, names: list[str]) -> pd.DataFrame:
    cols = {}
    for t in names:
        df = STORE.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if not df.empty:
            cols[t] = df.set_index("ts")[field]
    return pd.DataFrame(cols).sort_index()


def model_signal(bundle: dict[str, pd.DataFrame], *, frac: float = 0.25) -> pd.DataFrame:
    o, c = bundle["open"], bundle["close"]
    feats = {
        "overnight_mom": cs_zscore((o / c.shift(1) - 1.0).rolling(21).sum()),
        "intraday_rev": cs_zscore(-(c / o - 1.0).rolling(5).sum()),
        "st_reversal": cs_zscore(-(c / c.shift(5) - 1.0)),
    }
    score = ic_weight(feats, c.pct_change(fill_method=None), window=252)  # OOS-causal combine
    k = max(2, int(score.notna().any().sum() * frac))
    top = (score.rank(axis=1, ascending=False) <= k).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= k).astype(float)
    return (top / k - bot / k).where(score.notna().any(axis=1), 0.0).fillna(0.0)


def main() -> None:
    # qs-q3dn: 手抄的读盘循环换成单一取数入口。旧目录 market_data/us/stock 于
    # 2026-07-11 退役,列出来的 90 个名字与 config/baseline_universe.yaml 逐字一致,
    # 所以这次替换是**等价**的,不是换了个宇宙。
    names = list(baseline_close_panel().columns)
    o, c = _panel("open", names), _panel("close", names)
    print(f"OHLCV panel: {c.shape}")

    res = run_experiment(
        model_signal,
        {"close": c, "open": o},
        family="model_ic_combine",
        lookback=21,
        holding=5,
        n_trials=5,
        ledger_root=LedgerRoot.canonical(),
        exp_id="e2e_model_ic_combine",
    )
    print(
        f"\n[verdict] {res.verdict}  OOS Sharpe {res.sharpe:+.2f}  MaxDD {res.detail['max_dd']:.1%}"
    )
    for g in res.gates:
        print(f"  {g.severity.value.upper():4} {g.name}: {g.message}")

    t = res.detail["trades"]
    print("\n[trade-quality metrics (new)]")
    for k in ("n_trades", "win_rate", "profit_factor", "expectancy", "avg_bars", "best", "worst"):
        v = t.get(k)
        print(
            f"  {k:14} {v:.4f}"
            if isinstance(v, (int, float)) and np.isfinite(v)
            else f"  {k:14} {v}"
        )


if __name__ == "__main__":
    main()
