"""End-to-end: the portfolio-construction hook on real committed OHLCV.

Runs the SAME cross-sectional signal through the mandatory ``run_experiment``
chokepoint twice — once raw, once with a turnover-reducing constructor
(``turnover_blend(lam=0.8)``) wired in via the new ``construct=`` hook — and
prints both verdicts, OOS Sharpe, MaxDD and the trade stats. A short-horizon
reversal signal trades a lot; the constructor should hold the book longer
(higher ``avg_bars``), i.e. cut turnover, on real data.

    uv run python research/portfolio_construct_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd

from quant.data.provision import baseline_close_panel
from quant.experiment.harness import ConstructFn, ExperimentResult, run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.portfolio.construction import turnover_blend

UNIVERSE = [
    "AAPL",
    "MSFT",
    "AMZN",
    "GOOGL",
    "JPM",
    "XOM",
    "JNJ",
    "PG",
    "CVX",
    "KO",
    "AXP",
    "BAC",
    "CAT",
    "CSCO",
    "DIS",
]
START = datetime(2010, 1, 1, tzinfo=UTC)
END = datetime(2024, 12, 31, tzinfo=UTC)
LEDGER = LedgerRoot.canonical()


def _baseline_subset(codes: list[str]) -> pd.DataFrame:
    """基线面板裁到本脚本自己的名单(qs-q3dn)。

    旧代码逐个 ``store.read_bars`` 读退役的 ``market_data`` 根,2026-07-11 之后一律
    FileNotFoundError。改读单一取数入口,但**保留本脚本原有的宇宙** —— 直接换成整个
    90 名基线会静默改变这个实验测的是什么,而静默改变宇宙正是这一轮在消灭的错误类型。

    缺名**大声失败**:悄悄少几只等于换了个宇宙还不告诉你。
    """
    panel = baseline_close_panel()
    missing = [c for c in codes if c not in panel.columns]
    if missing:
        raise RuntimeError(f"baseline panel missing {missing} — universe would silently shrink")
    return panel[codes]


def load_close_panel(symbols: list[str]) -> pd.DataFrame:
    """(dates x tickers) close panel from the committed CSV baseline — no network."""
    # qs-q3dn: 旧代码逐个读退役的 market_data 根,2026-07-11 起一律 FileNotFoundError。
    panel = _baseline_subset(list(symbols))
    if START is not None or END is not None:
        panel = panel.loc[(panel.index >= START) & (panel.index <= END)]
    return panel.dropna(how="any")


def reversal_signal(bundle: dict[str, pd.DataFrame], *, window: int = 5) -> pd.DataFrame:
    """Short-horizon cross-sectional reversal: long the biggest 5-day losers,
    equal-weight, rebalanced daily. Causal (only past closes), high turnover."""
    close = bundle["close"]
    past_ret = close.pct_change(window, fill_method=None)
    losers = past_ret.rank(axis=1, ascending=True) <= (close.shape[1] // 2)
    w = losers.astype(float)
    return w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


def blend(lam: float) -> ConstructFn:
    """Adapt ``turnover_blend`` to the ``(weights, bundle) -> weights`` hook shape."""

    def _construct(weights: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return turnover_blend(weights, lam=lam)

    return _construct


def _report(tag: str, res: ExperimentResult) -> None:
    trades = res.detail["trades"]
    print(
        f"{tag:18} verdict={res.verdict:7}  "
        f"sharpe={res.sharpe:6.2f}  "
        f"maxDD={res.detail['max_dd']:7.2%}  "
        f"n_trades={trades['n_trades']:.0f}  avg_bars={trades['avg_bars']:.2f}  "
        f"profit_factor={trades['profit_factor']:.2f}"
    )


def main() -> None:
    close = load_close_panel(UNIVERSE)
    print(
        f"committed close panel {close.shape}  {close.index[0].date()} .. {close.index[-1].date()}\n"
    )
    bundle = {"close": close}
    common = dict(
        family="xs_reversal",
        lookback=5,
        holding=5,
        n_trials=4,
        periods_per_year=252,
    )

    raw = run_experiment(
        reversal_signal, bundle, ledger_root=LEDGER, exp_id="construct_raw", **common
    )
    blended = run_experiment(
        reversal_signal,
        bundle,
        ledger_root=LEDGER,
        exp_id="construct_blend",
        construct=blend(0.8),
        **common,
    )

    _report("raw", raw)
    _report("turnover_blend.8", blended)

    cut = blended.detail["trades"]["avg_bars"] / max(raw.detail["trades"]["avg_bars"], 1e-9)
    print(
        f"\nconstructor held positions {cut:.1f}x longer on average "
        f"(avg_bars {raw.detail['trades']['avg_bars']:.2f} -> "
        f"{blended.detail['trades']['avg_bars']:.2f}) — lower turnover, same gated pipeline."
    )


if __name__ == "__main__":
    main()
