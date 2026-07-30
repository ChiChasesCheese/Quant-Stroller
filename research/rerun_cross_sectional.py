"""Re-run the three cross-sectional equity factors through the mandatory run_experiment
chokepoint, on the canonical clean dataset (PIT + adjusted + robust-cleaned).

This is the definitive verdict: clean data, automatic leakage gate, deflated Sharpe.

    uv run python research/rerun_cross_sectional.py
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.data.artifacts import load_artifact
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

ARTIFACT_VERSION = "9bea68f524e0ce91"  # sp500_pit_adjusted, see research/pit_data_quality.md
LEDGER = LedgerRoot.canonical()
TOP_K = 80


def _equal_weight(sel: pd.DataFrame) -> pd.DataFrame:
    return sel.div(sel.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


def low_beta_tilt(
    bundle: dict[str, pd.DataFrame], *, lookback: int = 252, top_k: int = TOP_K
) -> pd.DataFrame:
    """BAB (long-only): long the lowest-beta names vs the equal-weight market. Causal."""
    rets = bundle["close"].pct_change(fill_method=None)
    mkt = rets.mean(axis=1)
    beta = rets.rolling(lookback).cov(mkt).div(mkt.rolling(lookback).var(), axis=0)
    return _equal_weight((beta.rank(axis=1, ascending=True) <= top_k).astype(float))


def residual_momentum(
    bundle: dict[str, pd.DataFrame],
    *,
    reg: int = 252,
    mom: int = 252,
    gap: int = 21,
    top_k: int = TOP_K,
) -> pd.DataFrame:
    """Idiosyncratic momentum: 12-1 cumulative market-residual return. Causal."""
    rets = bundle["close"].pct_change(fill_method=None)
    mkt = rets.mean(axis=1)
    beta = rets.rolling(reg).cov(mkt).div(mkt.rolling(reg).var(), axis=0)
    resid = rets.sub(beta.mul(mkt, axis=0))
    cum = resid.shift(gap).rolling(mom - gap).sum()
    return _equal_weight((cum.rank(axis=1, ascending=False) <= top_k).astype(float))


def high_52w(
    bundle: dict[str, pd.DataFrame], *, window: int = 252, top_k: int = TOP_K
) -> pd.DataFrame:
    """George-Hwang: long names nearest their trailing 252-day high. Causal."""
    close = bundle["close"]
    ratio = close / close.rolling(window).max()
    return _equal_weight((ratio.rank(axis=1, ascending=False) <= top_k).astype(float))


def main() -> None:
    close = load_artifact("sp500_pit_adjusted", ARTIFACT_VERSION, root="data/artifacts")
    print(f"canonical dataset {close.shape}  (PIT + adjusted + robust-cleaned)\n")

    runs = [
        ("bab", low_beta_tilt, 252, 21, 5),
        ("residual_momentum", residual_momentum, 252, 21, 6),
        ("high52w", high_52w, 252, 21, 5),
    ]
    print(f"{'strategy':18} {'verdict':8} {'sharpe':>7}  failing gates")
    for family, fn, lookback, holding, n_trials in runs:
        res = run_experiment(
            fn,
            {"close": close},
            family=family,
            lookback=lookback,
            holding=holding,
            n_trials=n_trials,
            ledger_root=LEDGER,
            exp_id=f"clean_{family}",
        )
        fails = [g.name for g in res.gates if g.severity.value == "fail"]
        print(f"{family:18} {res.verdict:8} {res.sharpe:>7.2f}  {fails}")


if __name__ == "__main__":
    main()
