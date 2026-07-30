"""KAMA efficiency-ratio trend on US equity — BACKLOG C10 (the last scout candidate).

Kaufman's Adaptive Moving Average speeds up in clean trends and slows down in chop via the
efficiency ratio ER = |net change| / sum|changes| over a window. The idea: a trend filter that
adapts its own smoothing should beat a fixed-window MA — hold SPX while it is above its KAMA.

The pre-declared GUARD (why this stayed C10, "the 17th TSMOM"): a trend filter only earns a
slot if it DECORRELATES from the trend exposure we already run. So the verdict is not the bare
Sharpe — it is whether the KAMA-trend return stream is meaningfully different from a plain
MA200 filter on the same asset. If corr is ~1, KAMA is a fixed MA wearing an adaptive hat.

    uv run python research/kama_trend_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.data.macro.ingest import macro_panel
from quant.data.macro.store import MacroStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

START = datetime(2004, 1, 1, tzinfo=UTC)
LEDGER = LedgerRoot.canonical()
MA_WINDOW = 200


def _bundle() -> dict[str, pd.DataFrame]:
    store = MacroStore(root="market_data/macro")
    panel = macro_panel(["SPX"], START, datetime.now(tz=UTC), store=store).ffill().dropna()
    return {"close": panel[["SPX"]]}


def kama(close: pd.Series, *, er_window: int = 10, fast: int = 2, slow: int = 30) -> pd.Series:
    """Kaufman Adaptive MA. ER scales the smoothing constant between a fast and a slow EMA;
    the recursion is causal (KAMA[t] uses close[t] and KAMA[t-1] only)."""
    change = (close - close.shift(er_window)).abs()
    vol = close.diff().abs().rolling(er_window).sum()
    er = (change / vol).replace([np.inf, -np.inf], 0.0).fillna(0.0)
    fast_sc, slow_sc = 2.0 / (fast + 1), 2.0 / (slow + 1)
    sc = (er * (fast_sc - slow_sc) + slow_sc) ** 2
    out = np.empty(len(close))
    prev = float(close.iloc[0])
    for i, (c, s) in enumerate(zip(close.to_numpy(), sc.to_numpy(), strict=False)):
        prev = prev + s * (c - prev)
        out[i] = prev
    return pd.Series(out, index=close.index)


def kama_trend(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Hold while close is above its KAMA (adaptive trend intact), else cash."""
    close = bundle["close"]["SPX"]
    sig = (close > kama(close)).astype(float)
    return pd.DataFrame({"SPX": sig}).reindex(bundle["close"].index).fillna(0.0)


def ma200_trend(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """The GUARD baseline: hold while close > 200-day MA (the trend exposure we already run)."""
    close = bundle["close"]["SPX"]
    ma = close.rolling(MA_WINDOW, min_periods=MA_WINDOW).mean()
    return (
        pd.DataFrame({"SPX": (close > ma).astype(float)}).reindex(bundle["close"].index).fillna(0.0)
    )


def main() -> None:
    bundle = _bundle()
    n = len(bundle["close"])
    print(
        f"SPX sample: {n} days {bundle['close'].index[0].date()} -> {bundle['close'].index[-1].date()}\n"
    )

    results = {}
    for tag, fn in {"kama_trend": kama_trend, "ma200_trend": ma200_trend}.items():
        res = run_experiment(
            fn,
            bundle,
            family="kama_trend",
            lookback=MA_WINDOW,
            holding=1,
            n_trials=1,  # one genuine new rule (KAMA); MA200 is the incumbent benchmark
            ledger_root=LEDGER,
            market="us.stock",
            exp_id=f"e2e_{tag}",
        )
        results[tag] = res
        print(
            f"{tag:12} {res.verdict:7} Sharpe {res.sharpe:+.2f}  MaxDD {res.detail['max_dd']:+.1%}"
        )

    # the guard: does KAMA-trend DECORRELATE from the MA200 we already run?
    kr = results["kama_trend"].detail["oos_returns"]
    mr = results["ma200_trend"].detail["oos_returns"]
    idx = kr.index.intersection(mr.index)
    corr = float(np.corrcoef(kr.reindex(idx).fillna(0.0), mr.reindex(idx).fillna(0.0))[0, 1])
    combo = compute_metrics((1.0 + 0.5 * (kr.reindex(idx) + mr.reindex(idx)).fillna(0.0)).cumprod())
    print(
        f"\n--- the guard (KAMA vs the trend we already run) ---\n"
        f"corr(KAMA-trend, MA200-trend) = {corr:+.2f}   |   50/50 blend Sharpe {combo.sharpe:+.2f}"
    )
    print(
        "reading it: unless corr is well below ~0.9 AND KAMA clears the gate, adaptive trend is "
        "a fixed MA in disguise — the 17th TSMOM, redundant with the trend book, not a new sleeve."
    )


if __name__ == "__main__":
    main()
