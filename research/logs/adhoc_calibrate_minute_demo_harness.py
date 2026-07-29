"""Ad-hoc: run the calibrated rho=0.04/seed=6 synthetic full-turnover signal through the REAL
run_experiment harness (DSR gate etc.), daily vs minute cost_model, to check the verdict actually
flips -- not just the toy Sharpe calc in adhoc_calibrate_minute_demo.py."""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "src")
import numpy as np
import pandas as pd

from quant.backtest.costs import ProfileCost
from quant.experiment.harness import run_experiment


def make_panel(n: int, cols: int, rho: float, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    r = np.zeros((n, cols))
    prev = rng.normal(0.0, 0.01, cols)
    for t in range(n):
        eps = rng.normal(0.0, 0.01, cols)
        r[t] = rho * prev + eps
        prev = r[t]
    idx = pd.date_range("2018-01-01", periods=n, freq="B", tz="UTC")
    close = 100 * np.cumprod(1 + r, axis=0)
    return pd.DataFrame(close, index=idx, columns=[f"S{i}" for i in range(cols)])


def top1_weights(bundle: dict) -> pd.DataFrame:
    close = bundle["close"]
    r = close.pct_change(1, fill_method=None)
    top = r.rank(axis=1, ascending=False) <= 1
    w = top.astype(float)
    return w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


for n, rho, seed in [
    (5000, 0.075, 6),
    (5000, 0.08, 6),
    (5000, 0.08, 1),
    (6000, 0.07, 6),
    (6000, 0.075, 6),
    (6000, 0.08, 6),
    (7000, 0.07, 6),
    (7000, 0.075, 6),
]:
    close = make_panel(n, 6, rho, seed)
    bundle = {"close": close}
    with tempfile.TemporaryDirectory() as td:
        daily = run_experiment(
            top1_weights,
            bundle,
            family="minute_demo",
            lookback=1,
            holding=1,
            n_trials=1,
            ledger_root=Path(td),
            market="us.stock",
            cost_model=ProfileCost(market="us.stock", scenario="central"),
        )
        minute = run_experiment(
            top1_weights,
            bundle,
            family="minute_demo",
            lookback=1,
            holding=1,
            n_trials=1,
            ledger_root=Path(td),
            market="us.stock",
            cost_model=ProfileCost(market="us.stock", scenario="central", cadence="minute"),
        )
    dsr_daily = next(g for g in daily.gates if g.name == "deflated_sharpe")
    dsr_minute = next(g for g in minute.gates if g.name == "deflated_sharpe")
    print(
        f"n={n} rho={rho} seed={seed}: daily verdict={daily.verdict} sharpe={daily.sharpe:.2f} "
        f"prob={dsr_daily.detail['prob']:.2f} | "
        f"minute verdict={minute.verdict} sharpe={minute.sharpe:.2f} prob={dsr_minute.detail['prob']:.2f}"
    )
