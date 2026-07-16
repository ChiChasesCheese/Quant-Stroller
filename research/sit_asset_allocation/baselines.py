"""Classical long-only baselines on the SIT paper universe / OOS window.

Matches the paper's evaluation protocol as closely as practical offline:
long-only, fully invested, rebalanced on the official ~20-trading-day calendar
(``REBAL_DATES`` from the upstream ``exp/exp_main.py``), zero risk-free rate,
test window 2020-01-01 → 2024-12-27.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd
from metrics import compute_metrics
from scipy.cluster.hierarchy import leaves_list, linkage
from scipy.spatial.distance import squareform

# Official rebalance calendar from Yoontae6719/SIT exp/exp_main.py
REBAL_DATES_STR = [
    "2020-01-03",
    "2020-01-31",
    "2020-03-02",
    "2020-03-30",
    "2020-04-28",
    "2020-05-27",
    "2020-06-24",
    "2020-07-23",
    "2020-08-20",
    "2020-09-18",
    "2020-10-16",
    "2020-11-13",
    "2020-12-14",
    "2021-01-13",
    "2021-02-11",
    "2021-03-12",
    "2021-04-12",
    "2021-05-10",
    "2021-06-08",
    "2021-07-07",
    "2021-08-04",
    "2021-09-01",
    "2021-09-30",
    "2021-10-28",
    "2021-11-26",
    "2021-12-27",
    "2022-01-25",
    "2022-02-23",
    "2022-03-23",
    "2022-04-21",
    "2022-05-19",
    "2022-06-17",
    "2022-07-19",
    "2022-08-16",
    "2022-09-14",
    "2022-10-12",
    "2022-11-09",
    "2022-12-08",
    "2023-01-09",
    "2023-02-07",
    "2023-03-08",
    "2023-04-05",
    "2023-05-04",
    "2023-06-02",
    "2023-07-03",
    "2023-08-01",
    "2023-08-29",
    "2023-09-27",
    "2023-10-25",
    "2023-11-22",
    "2023-12-21",
    "2024-01-23",
    "2024-02-21",
    "2024-03-20",
    "2024-04-18",
    "2024-05-16",
    "2024-06-14",
    "2024-07-16",
    "2024-08-13",
    "2024-09-11",
    "2024-10-09",
    "2024-11-06",
    "2024-12-05",
]
REBAL_DATES = pd.to_datetime(REBAL_DATES_STR)


def load_prices(csv_path: str, n_assets: int) -> pd.DataFrame:
    df = pd.read_csv(csv_path, parse_dates=["Date"]).set_index("Date").sort_index()
    return df.iloc[:, :n_assets].ffill().dropna(how="any")


def _ew(cov: np.ndarray, mu: np.ndarray | None = None) -> np.ndarray:
    del mu
    n = cov.shape[0]
    return np.full(n, 1.0 / n)


def _gmv(cov: np.ndarray, mu: np.ndarray | None = None) -> np.ndarray:
    del mu
    n = cov.shape[0]
    # long-only GMV via projected inverse-variance on correlation-shrunk cov
    try:
        inv = np.linalg.pinv(cov)
        w = inv @ np.ones(n)
        w = np.clip(w, 0.0, None)
        if w.sum() <= 0:
            return _ew(cov)
        return w / w.sum()
    except np.linalg.LinAlgError:
        return _ew(cov)


def _hrp(cov: np.ndarray, mu: np.ndarray | None = None) -> np.ndarray:
    """Hierarchical Risk Parity (Lopez de Prado 2016), long-only."""
    del mu
    n = cov.shape[0]
    vol = np.sqrt(np.clip(np.diag(cov), 1e-12, None))
    corr = cov / np.outer(vol, vol)
    corr = np.clip(corr, -1.0, 1.0)
    dist = np.sqrt(np.clip(0.5 * (1.0 - corr), 0.0, None))
    np.fill_diagonal(dist, 0.0)
    link = linkage(squareform(dist, checks=False), method="single")
    order = leaves_list(link)

    def _cluster_var(items: list[int]) -> float:
        sub = cov[np.ix_(items, items)]
        ivp = 1.0 / np.clip(np.diag(sub), 1e-12, None)
        w = ivp / ivp.sum()
        return float(w @ sub @ w)

    def _recurse(items: list[int]) -> np.ndarray:
        if len(items) == 1:
            out = np.zeros(n)
            out[items[0]] = 1.0
            return out
        # split by linkage leaves order contiguity
        mid = len(items) // 2
        left, right = items[:mid], items[mid:]
        wl, wr = _recurse(left), _recurse(right)
        vl, vr = _cluster_var(left), _cluster_var(right)
        alpha = 1.0 - vl / (vl + vr + 1e-12)
        return alpha * wl + (1.0 - alpha) * wr

    items = order.tolist()
    w = _recurse(items)
    w = np.clip(w, 0.0, None)
    return w / w.sum()


WeightFn = Callable[[np.ndarray, np.ndarray | None], np.ndarray]


def run_baseline(
    prices: pd.DataFrame,
    weight_fn: WeightFn,
    *,
    lookback: int = 252,
    test_start: str = "2020-01-01",
    test_end: str = "2024-12-27",
) -> tuple[pd.Series, dict[str, float]]:
    """Walk the official rebalance calendar; hold weights until next rebalance."""
    rets = prices.pct_change().fillna(0.0)
    test_idx = rets.loc[test_start:test_end].index
    rebal = [d for d in REBAL_DATES if d in rets.index and test_idx[0] <= d <= test_idx[-1]]
    if not rebal:
        # fall back to every ~20 trading days inside the test window
        rebal = list(test_idx[::20])

    weights = pd.DataFrame(index=test_idx, columns=prices.columns, dtype=float)
    current: np.ndarray | None = None
    for t in test_idx:
        if current is None or t in set(rebal):
            hist = rets.loc[:t].iloc[-lookback - 1 : -1]  # causal: exclude t
            if len(hist) < 30:
                current = _ew(np.eye(prices.shape[1]))
            else:
                cov = hist.cov().values
                mu = hist.mean().values
                current = weight_fn(cov, mu)
        weights.loc[t] = current

    port = (weights * rets.loc[test_idx]).sum(axis=1)
    return port, compute_metrics(port.values)


BASELINES: dict[str, WeightFn] = {
    "EW": _ew,
    "GMV": _gmv,
    "HRP": _hrp,
}


def run_all_baselines(csv_path: str, n_assets: int) -> dict[str, dict[str, float]]:
    prices = load_prices(csv_path, n_assets)
    out: dict[str, dict[str, float]] = {}
    for name, fn in BASELINES.items():
        _, met = run_baseline(prices, fn)
        out[name] = met
    return out
