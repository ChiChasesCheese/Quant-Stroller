"""Pin the public API surface: the Citadel-style framework is importable from the package
front doors (`quant.portfolio`, `quant.experiment`), not just deep module paths.
"""

from __future__ import annotations

import importlib


def test_portfolio_public_api() -> None:
    pkg = importlib.import_module("quant.portfolio")
    expected = {
        "PodRiskLimits",
        "AllocationResult",
        "allocate",
        "pod_stopout",
        "cap_gross",
        "gross_exposure",
        "net_exposure",
        "rolling_sharpe_weights",
        "correlation_penalty",
        "cap_weights",
        "bounded_max_sharpe",
        "rolling_alpha_blend",
        "hierarchical_risk_parity",
        "beta_hedge",
        "rolling_beta",
        "factor_exposures",
        "value_at_risk",
        "expected_shortfall",
    }
    assert expected <= set(pkg.__all__)
    for name in expected:
        assert callable(getattr(pkg, name))  # actually importable, not just listed


def test_execution_public_api() -> None:
    pkg = importlib.import_module("quant.execution")
    expected = {
        "optimal_execution_trajectory",
        "ExecutionSchedule",
        "AcBatchConfig",
        "LiveEngine",
    }
    assert expected <= set(pkg.__all__)
    for name in expected:
        assert getattr(pkg, name) is not None


def test_experiment_public_api() -> None:
    pkg = importlib.import_module("quant.experiment")
    expected = {
        "gate_book",
        "BookResult",
        "book_diversification_gate",
        "reconcile",
        "ReconcileResult",
        "signal_catalog",
        "feed_ensemble",
        "feed_gate_book",
        "strategy_corr_matrix",
    }
    assert expected <= set(pkg.__all__)
    for name in expected:
        assert getattr(pkg, name) is not None


def test_pod_book_round_trips_through_the_front_door() -> None:
    # a minimal end-to-end using only the package-level imports
    import numpy as np
    import pandas as pd

    from quant.portfolio import allocate

    idx = pd.date_range("2015-01-01", periods=800, freq="B", tz="UTC")
    pods = {
        c: pd.Series(np.random.default_rng(s).normal(0.0008, 0.01, 800), index=idx)
        for s, c in enumerate(["a", "b"])
    }
    res = allocate(pods, window=126)
    assert set(res.weights.columns) == {"a", "b"}
