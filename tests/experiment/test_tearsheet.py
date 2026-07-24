"""tearsheet (qs-kuuy) — the standardized benchmark-relative report, tests-as-spec.

The disaster this pins: an absolute Sharpe that is mostly market beta read as alpha. The report
makes the benchmark mandatory (no alpha/beta separation → no report) and flags beta-domination.
"""

from __future__ import annotations

import inspect

import numpy as np
import pandas as pd
import pytest

from quant.core.audit import Severity
from quant.experiment.tearsheet import Tearsheet, report_gate, strategy_tearsheet


def _series(vals: np.ndarray) -> pd.Series:
    idx = pd.date_range("2015-01-01", periods=len(vals), freq="B", tz="UTC")
    return pd.Series(vals, index=idx)


def test_benchmark_is_a_required_argument() -> None:
    # the whole point: you cannot produce a report without the alpha/beta separation.
    params = inspect.signature(strategy_tearsheet).parameters
    assert params["benchmark"].default is inspect.Parameter.empty
    assert params["benchmark"].kind is inspect.Parameter.KEYWORD_ONLY


def test_pure_beta_strategy_is_flagged_beta_dominated() -> None:
    # a book that is just 1.5x the benchmark (leverage, zero alpha): high absolute Sharpe, but
    # its excess over the benchmark carries none of it → beta_dominated, and report_gate WARNs.
    rng = np.random.default_rng(0)
    bench = _series(rng.normal(0.0004, 0.01, 1500))
    book = _series(1.5 * bench.to_numpy())  # pure beta, no idiosyncratic alpha
    ts = strategy_tearsheet(book, benchmark=bench, family="lev", benchmark_name="mkt")
    assert ts.beta == pytest.approx(1.5, abs=0.05)
    assert ts.sharpe > 0.3  # looks like a real book on absolute Sharpe...
    assert ts.beta_dominated  # ...but it is all beta
    g = report_gate(ts)
    assert g.name == "report_beta_dominated" and g.severity is Severity.WARN


def test_real_alpha_survives_the_benchmark() -> None:
    # benchmark beta PLUS an independent positive-drift alpha stream → excess Sharpe is real.
    rng = np.random.default_rng(1)
    bench = _series(rng.normal(0.0003, 0.01, 2000))
    alpha = _series(rng.normal(0.0004, 0.004, 2000))  # idiosyncratic edge, low vol
    book = _series(bench.to_numpy() + alpha.to_numpy())
    ts = strategy_tearsheet(book, benchmark=bench, family="alpha", benchmark_name="mkt")
    assert ts.alpha_sharpe > 0.5  # residual (beta-removed) alpha is real
    assert not ts.beta_dominated
    assert report_gate(ts).severity is Severity.OK


def test_report_carries_the_full_standard_set_including_tail_and_honesty() -> None:
    rng = np.random.default_rng(2)
    bench = _series(rng.normal(0.0003, 0.01, 800))
    book = _series(rng.normal(0.0005, 0.012, 800))
    ts = strategy_tearsheet(book, benchmark=bench, n_trials=40, periods_per_year=252)
    s = ts.summary()
    # the whole standard set is present (comparability), incl. tail + the honest campaign count
    for k in (
        "sharpe",
        "sortino",
        "calmar",
        "max_drawdown",
        "var_95",
        "cvar_95",
        "beta",
        "alpha_ann",
        "information_ratio",
        "alpha_sharpe",
        "n_trials",
    ):
        assert k in s
    assert s["n_trials"] == 40
    assert ts.cvar_95 <= ts.var_95  # expected shortfall is at least as bad as VaR
    assert isinstance(ts, Tearsheet)


def test_too_few_observations_raises_not_silently_zeros() -> None:
    with pytest.raises(ValueError, match=">=2 aligned"):
        strategy_tearsheet(_series(np.array([0.01])), benchmark=_series(np.array([0.01])))
