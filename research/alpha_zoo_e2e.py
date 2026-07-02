"""Alpha-zoo ensemble tracer: ~71 causal features -> rolling-ridge ensemble -> honest verdict.

Proves the whole breadth pipeline end to end on real data:
  OHLCV bundle (NpzMatrixSource) -> Alpha101 + Alpha158-style features -> cross-sectional
  causal ML ensemble (model.combine.rolling_ridge) -> rank-IC + long-short return ->
  honesty_report / DSR gate, plus mean|beta| feature importance (interpretability).

Everyone builds the alpha zoo; the point here is to VALIDATE the ensemble (not each alpha)
through our anti-self-deception battery. Verdict is reported honestly — no tuning to a PASS.

    scripts/fornax 'python research/alpha_zoo_e2e.py'
"""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pandas as pd

from quant.alpha import alpha101, systematic
from quant.backtest.metrics import compute_metrics
from quant.data.sources.npz_matrix_src import NpzMatrixSource
from quant.experiment.gates import deflated_sharpe_gate
from quant.experiment.stats import honesty_report
from quant.model.combine import rank_ic, rolling_ridge, rolling_ridge_betas

TOP_N = 300
WINDOWS = (10, 20, 60)
START = "2008-01-01"
FEE_BPS = 10.0
N_TRIALS = 30  # honest: feature-set + model design choices


def _xs_ls(score: pd.DataFrame, frac: float = 0.2) -> pd.DataFrame:
    n = score.notna().sum(axis=1)
    k = (n * frac).clip(lower=1).astype(int)
    long = score.rank(axis=1, ascending=False).le(k, axis=0).astype(float)
    short = score.rank(axis=1, ascending=True).le(k, axis=0).astype(float)
    w = long.div(long.sum(axis=1).replace(0, np.nan), axis=0) - short.div(
        short.sum(axis=1).replace(0, np.nan), axis=0
    )
    return w.fillna(0.0)


def _hold(w: pd.DataFrame, h: int) -> pd.DataFrame:
    """Rebalance every ``h`` bars, hold weights in between (cuts turnover ~h x)."""
    keep = pd.Series(np.arange(len(w)) % h == 0, index=w.index)
    return w.where(keep, np.nan).ffill().fillna(0.0)


def main() -> None:
    ds = Path(os.path.expanduser("~/dataset"))
    src = NpzMatrixSource(ds / "stock_data" / "us", market_full="us.stock")
    b = src.ohlcv_panels(top_n=TOP_N, min_days=750, start=pd.Timestamp(START, tz="UTC"))
    # winsorize the survivorship-free wide panel (micro-cap split artifacts blow up otherwise)
    for k in ("open", "high", "low", "close"):
        b[k] = b[k].where(b[k] >= 5.0)
    close = b["close"]
    ret = close.pct_change(fill_method=None).clip(-0.6, 1.0)
    print(
        f"universe: {close.shape[1]} names x {close.shape[0]} days ({close.index.min().date()}..{close.index.max().date()})"
    )

    feats = {**alpha101.compute_all(b), **systematic.systematic_features(b, WINDOWS)}
    print(
        f"features: {len(feats)} ({len(alpha101.ALPHA101)} Alpha101 + {len(feats) - len(alpha101.ALPHA101)} systematic)"
    )

    fwd = ret.shift(-1)  # next-day return, observable at t+1
    score = rolling_ridge(feats, fwd, train=252 * 3, refit=21, alpha=10.0)
    start = score.dropna(how="all").index.min()

    ic = rank_ic(score, fwd)
    print("\n=== ENSEMBLE (rolling-ridge over the alpha zoo) ===")
    print(
        f"  rank-IC mean {ic.mean():.4f}  (std {ic.std():.4f}, IR {ic.mean() / (ic.std() + 1e-12):.2f})"
    )
    print("\n  by rebalance frequency (cost sensitivity — slow features favor lower turnover):")
    w_raw = _xs_ls(score, 0.2)
    for h, label in [(1, "daily"), (5, "weekly"), (21, "monthly")]:
        wh = _hold(w_raw, h)
        cost = wh.diff().abs().sum(axis=1) * FEE_BPS / 1e4
        pnl = ((wh.shift(1) * ret).sum(axis=1) - cost).dropna()
        pnl = pnl[pnl.index >= start]
        m = compute_metrics((1 + pnl).cumprod(), periods_per_year=252)
        g = deflated_sharpe_gate(pnl, n_trials=N_TRIALS, periods_per_year=252)
        hr = honesty_report(pnl, n_trials=N_TRIALS, periods_per_year=252)
        print(
            f"    [{label:<7} h={h:>2}] Sharpe {m.sharpe:+.2f} | CAGR {100 * m.summary().get('cagr', 0):+.1f}% "
            f"| MaxDD {100 * m.max_drawdown:.1f}% | skew {pnl.skew():+.1f} | DSR {g.severity.value} | signif {hr.significant}"
        )

    # interpretability: mean |beta| feature importance
    betas = rolling_ridge_betas(feats, fwd, train=252 * 3, refit=21, alpha=10.0)
    imp = betas.abs().mean().sort_values(ascending=False)
    print("\n  top-12 features by mean|beta| (interpretability):")
    for name, val in imp.head(12).items():
        print(f"    {name:<10} {val:.4f}")


if __name__ == "__main__":
    main()
