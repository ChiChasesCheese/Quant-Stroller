"""Tests-as-spec for sim-vs-live reconciliation (EPIC D).

The research flags sim-vs-live reconciliation + alpha-decay monitoring as the next gap
after the two backtest gates: most backtest-to-live failures are unrealistic cost/slippage
assumptions, and post-deployment alpha decay is a robust empirical property. ``reconcile``
quantifies the gap between a paper (backtest) stream and a realized (live) one.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.experiment.reconcile import ReconcileResult, reconcile


def _series(vals: np.ndarray) -> pd.Series:
    idx = pd.date_range("2018-01-01", periods=len(vals), freq="B", tz="UTC")
    return pd.Series(vals, index=idx)


def test_identical_streams_reconcile_perfectly() -> None:
    rng = np.random.default_rng(0)
    paper = _series(rng.normal(0.0006, 0.01, 1000))
    res = reconcile(paper, paper.copy())
    assert isinstance(res, ReconcileResult)
    assert res.correlation > 0.999
    assert res.tracking_error < 1e-9
    assert abs(res.mean_drift) < 1e-9
    assert abs(res.sharpe_decay) < 1e-9
    assert res.hit_rate > 0.999


def test_constant_cost_drag_shows_negative_drift_and_decay() -> None:
    rng = np.random.default_rng(1)
    paper = _series(rng.normal(0.0008, 0.01, 1500))
    live = paper - 0.0002  # a steady cost/slippage drag the backtest didn't model
    res = reconcile(live, paper)  # reconcile(live, paper): how live compares to paper
    assert res.mean_drift < 0.0  # live earns less than paper on average
    assert res.sharpe_decay < 0.0  # realized Sharpe decays vs paper
    assert res.correlation > 0.999  # but they still move together (only a level shift)
    assert res.tracking_error < 1e-6  # a constant shift adds no return-to-return noise


def test_idiosyncratic_noise_inflates_tracking_error() -> None:
    rng = np.random.default_rng(2)
    paper = _series(rng.normal(0.0006, 0.01, 1500))
    live = paper + _series(rng.normal(0.0, 0.004, 1500))  # execution noise around paper
    res = reconcile(live, paper)
    assert res.tracking_error > 0.0
    assert res.correlation < 0.95  # the noise pulls them apart


def test_reconcile_aligns_and_reports_overlap() -> None:
    rng = np.random.default_rng(3)
    paper = _series(rng.normal(0.0006, 0.01, 800))
    live = paper.iloc[200:].copy()  # live started later -> only the overlap is compared
    res = reconcile(live, paper)
    assert res.n == 600
    assert set(res.summary()) >= {
        "n",
        "correlation",
        "tracking_error",
        "mean_drift",
        "paper_sharpe",
        "live_sharpe",
        "sharpe_decay",
        "hit_rate",
    }
