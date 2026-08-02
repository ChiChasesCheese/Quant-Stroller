"""Signal combination: does a composite of many weak OHLCV signals beat any single one?

Every single factor we tried (static or creative) REJECTed on a narrow universe. The
hypothesis: weak signals (IC ~0.02 each) combine into something tradable. We build a
handful of cheap cross-sectional signals from the OHLCV we never fully used — overnight
momentum, intraday reversal, short-term reversal, 12-1 momentum, low-range, Amihud
illiquidity — z-score each cross-sectionally, and EQUAL-WEIGHT them (no fitted weights,
so no in-sample overfitting; each sign is set by literature prior). Long top / short
bottom of the composite, through run_experiment.

    uv run python research/signal_composite.py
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


def _panel(field: str, names: list[str]) -> pd.DataFrame:
    cols = {}
    for t in names:
        df = STORE.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if not df.empty:
            cols[t] = df.set_index("ts")[field]
    return pd.DataFrame(cols).sort_index()


def zscore(f: pd.DataFrame) -> pd.DataFrame:
    """Cross-sectional rank z-score per date — robust to outliers, comparable across signals."""
    r = f.rank(axis=1)
    return r.sub(r.mean(axis=1), axis=0).div(r.std(axis=1).replace(0, np.nan), axis=0)


def build_signals(o, h, low, c, v):  # type: ignore[no-untyped-def]
    """Each signal is oriented so that HIGH = expected outperformance (literature prior)."""
    ret = c.pct_change(fill_method=None)
    overnight = o / c.shift(1) - 1.0
    intraday = c / o - 1.0
    return {
        "overnight_mom": overnight.rolling(21).sum(),  # overnight returns persist
        "intraday_rev": -intraday.rolling(5).sum(),  # intraday returns reverse
        "st_reversal": -(c / c.shift(5) - 1.0),  # short-term reversal
        "mom_12_1": c.shift(21) / c.shift(252) - 1.0,  # 12-1 momentum
        "low_range": -((h - low) / c).rolling(21).mean(),  # low-volatility premium
        "illiq": (ret.abs() / (c * v)).rolling(21).mean(),  # Amihud illiquidity premium
    }


def ls_sharpe(score: pd.DataFrame, ret: pd.DataFrame, frac: float = 0.3) -> float:
    """Quick full-sample long/short Sharpe of a score (diagnostic, not the gated verdict)."""
    k = max(2, int(score.notna().any().sum() * frac))
    top = (score.rank(axis=1, ascending=False) <= k).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= k).astype(float)
    w = (top / k - bot / k).shift(1)
    port = (w * ret).sum(axis=1)
    return float(compute_metrics((1 + port).cumprod()).sharpe)


def composite_signal(bundle: dict[str, pd.DataFrame], *, frac: float = 0.3) -> pd.DataFrame:
    score = bundle["composite"]
    k = max(2, int(score.notna().any().sum() * frac))
    top = (score.rank(axis=1, ascending=False) <= k).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= k).astype(float)
    return (top / k - bot / k).where(score.notna().any(axis=1), 0.0).fillna(0.0)


def main() -> None:
    # qs-q3dn: 手抄的读盘循环换成单一取数入口。旧目录 market_data/us/stock 于
    # 2026-07-11 退役,列出来的 90 个名字与 config/baseline_universe.yaml 逐字一致,
    # 所以这次替换是**等价**的,不是换了个宇宙。
    names = list(baseline_close_panel().columns)
    o, h, low, c, v = (_panel(f, names) for f in ("open", "high", "low", "close", "volume"))
    ret = c.pct_change(fill_method=None)
    print(f"OHLCV panel: {c.shape}\n")

    signals = build_signals(o, h, low, c, v)
    zs = {k: zscore(s) for k, s in signals.items()}
    composite = sum(zs.values()) / len(zs)

    print("[diagnostic] full-sample long/short Sharpe (single signals vs composite):")
    for name, s in signals.items():
        print(f"  {name:16} {ls_sharpe(s, ret):+.2f}")
    print(f"  {'COMPOSITE':16} {ls_sharpe(composite, ret):+.2f}  <-- combination")

    print("\n[gated] composite via run_experiment:")
    res = run_experiment(
        composite_signal,
        {"close": c, "composite": composite},
        family="ohlcv_composite",
        lookback=21,
        holding=5,
        n_trials=7,
        ledger_root=LedgerRoot.canonical(),
        exp_id="ohlcv_composite",
    )
    print(
        f"  [verdict] {res.verdict}  OOS Sharpe {res.sharpe:+.2f}  MaxDD {res.detail['max_dd']:.1%}"
    )
    for g in res.gates:
        print(f"    {g.severity.value.upper():4} {g.name}: {g.message}")


if __name__ == "__main__":
    main()
