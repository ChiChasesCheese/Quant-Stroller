"""Evaluation protocol: first-occurrence table, rebalance/cost math, metrics."""

import numpy as np
import pandas as pd
import pytest

from quant.sit.backtest import (
    collect_return_table,
    collect_weight_table,
    official_metrics,
    rebalance_schedule,
    run_paper_backtest,
)
from quant.sit.dataset import SitSamples


def _samples(n: int, horizon: int, n_assets: int, dates: pd.DatetimeIndex) -> SitSamples:
    """Overlapping samples: sample i predicts dates[i : i+horizon]."""
    pred = np.stack([dates.to_numpy()[i : i + horizon] for i in range(n)])
    fut = np.zeros((n, horizon, n_assets), dtype=np.float32)
    for i in range(n):
        for t in range(horizon):
            fut[i, t] = i + t  # value encodes the date offset i+t
    zeros = np.zeros((n, horizon, n_assets, 2), dtype=np.float32)
    return SitSamples(
        x_sigs=zeros,
        cross_sigs=np.zeros((n, horizon, n_assets, n_assets, 1), dtype=np.float32),
        fut_ret=fut,
        date_feats=np.zeros((n, horizon, 3), dtype=np.float32),
        pred_dates=pred,
        assets=[f"A{k}" for k in range(n_assets)],
    )


def test_first_occurrence_rule() -> None:
    dates = pd.bdate_range("2023-01-02", periods=6)
    samples = _samples(n=3, horizon=3, n_assets=2, dates=dates)
    weights = np.zeros((3, 3, 2), dtype=np.float32)
    for i in range(3):
        for t in range(3):
            weights[i, t] = 10 * i + t  # trace which (sample, step) won

    table = collect_weight_table(samples, weights)
    assert len(table) == 5  # dates[0..4] covered
    # dates[0..2] come from sample 0 steps 0..2; dates[3] from sample 1 step 2; dates[4] sample 2
    assert table.iloc[0, 0] == 0.0
    assert table.iloc[2, 0] == 2.0
    assert table.iloc[3, 0] == 12.0
    assert table.iloc[4, 0] == 22.0

    rets = collect_return_table(samples)
    assert rets.iloc[3, 0] == 3.0  # i+t = 1+2 from first-occurrence sample 1


def test_rebalance_schedule_every_n_days() -> None:
    dates = pd.bdate_range("2020-01-01", periods=45)
    sched = rebalance_schedule(dates, step=20)
    assert list(sched) == [dates[0], dates[20], dates[40]]


def test_equity_loop_costs_and_holding() -> None:
    dates = pd.bdate_range("2023-01-02", periods=3)
    weights = pd.DataFrame([[1.0, 0.0], [0.0, 1.0], [0.5, 0.5]], index=dates, columns=["A", "B"])
    rets = pd.DataFrame([[0.10, 0.0], [0.0, 0.02], [0.04, 0.0]], index=dates, columns=["A", "B"])
    # rebalance only on day 0 -> weights held at [1, 0] throughout
    res = run_paper_backtest(
        weights, rets, rebalance_dates=pd.DatetimeIndex([dates[0]]), cost_bps=10.0
    )
    cap0 = 10_000.0
    cost0 = 1.0 * 10e-4 * cap0  # |1-0|+|0-0| = turnover 1 at 10 bps
    cap1 = cap0 + 0.10 * cap0 - cost0
    cap2 = cap1  # day 1: holds A, A returns 0
    cap3 = cap2 + 0.04 * cap2
    np.testing.assert_allclose(res.equity.to_numpy(), [cap1, cap2, cap3])
    assert res.daily_weights.iloc[-1].tolist() == [1.0, 0.0]
    assert res.metrics["FinalWealthFactor"] == pytest.approx(cap3 / cap0)


def test_official_metrics_formulas() -> None:
    rets = np.array([0.01, -0.02, 0.03, 0.0])
    equity = 100 * np.cumprod(np.concatenate([[1.0], 1 + rets]))
    m = official_metrics(equity, rets)
    assert m["Sharpe"] == pytest.approx(rets.mean() / rets.std() * np.sqrt(252))
    assert m["WinRate"] == pytest.approx(0.5)
    peak = np.maximum.accumulate(equity)
    assert m["MaxDrawdown"] == pytest.approx(np.max((peak - equity) / peak))
    assert m["FinalWealthFactor"] == pytest.approx(equity[-1] / equity[0])
