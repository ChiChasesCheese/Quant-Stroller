"""Ad-hoc calibration helper for qs-uci7's demo test (not committed as a test itself): find a
seed/rho for a synthetic full-turnover-every-bar (minute-like) signal whose gross edge clears the
daily central cost profile but not the minute central one -- the "looks like it passes the gate
without a minute cost model" trap the ticket describes."""

import sys

sys.path.insert(0, "src")
import numpy as np
import pandas as pd

from quant.core.cost_model import cost_profile

DAILY_CENTRAL = cost_profile("us.stock").central.total_bps / 1e4
MINUTE_CENTRAL = cost_profile("us.stock", cadence="minute").central.total_bps / 1e4
print(
    f"daily central one-way: {DAILY_CENTRAL * 1e4:.2f}bps  minute central: {MINUTE_CENTRAL * 1e4:.2f}bps"
)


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


def top1_weights(close: pd.DataFrame) -> pd.DataFrame:
    r = close.pct_change(1, fill_method=None)
    top = r.rank(axis=1, ascending=False) <= 1
    w = top.astype(float)
    return w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


for rho in [0.03, 0.04, 0.05, 0.06, 0.08, 0.10, 0.12, 0.15]:
    for seed in range(30):
        close = make_panel(800, 6, rho, seed)
        w = top1_weights(close)
        rets = close.pct_change(fill_method=None)
        # held book earns tomorrow's return of what it holds today (weight formed today, shift 1)
        held = w.shift(1).fillna(0.0)
        gross = (held * rets).sum(axis=1)
        turnover = w.diff().abs().sum(axis=1).fillna(0.0)
        net_daily = gross - turnover * DAILY_CENTRAL
        net_minute = gross - turnover * MINUTE_CENTRAL
        sh_daily = net_daily.mean() / net_daily.std() * np.sqrt(252)
        sh_minute = net_minute.mean() / net_minute.std() * np.sqrt(252)
        avg_turnover = turnover.mean()
        if sh_daily > 0.4 and sh_minute < -0.2:
            print(
                f"rho={rho} seed={seed}: turnover={avg_turnover:.2f} "
                f"sh_daily={sh_daily:.2f} sh_minute={sh_minute:.2f}"
            )
