from __future__ import annotations

import numpy as np
import pandas as pd

from quant.data.quality import Severity
from quant.experiment.gates import deflated_sharpe_gate
from quant.experiment.stats import expected_max_sharpe, probabilistic_sharpe_ratio


def test_psr_increases_with_sharpe() -> None:
    low = probabilistic_sharpe_ratio(0.2, 1000)
    high = probabilistic_sharpe_ratio(2.0, 1000)
    assert 0.0 <= low <= high <= 1.0
    assert high > 0.9


def test_expected_max_sharpe_grows_with_trials() -> None:
    assert expected_max_sharpe(50, 1.0) > expected_max_sharpe(2, 1.0) > 0


def test_dsr_gate_passes_strong_few_trials() -> None:
    rng = np.random.default_rng(0)
    r = pd.Series(rng.normal(0.001, 0.01, 1500))  # daily Sharpe ~ 0.1 -> annual ~1.6
    res = deflated_sharpe_gate(r, n_trials=2)
    assert res.severity is Severity.OK


def test_dsr_gate_fails_noise_many_trials() -> None:
    rng = np.random.default_rng(1)
    r = pd.Series(rng.normal(0.0, 0.01, 500))  # ~zero edge
    res = deflated_sharpe_gate(r, n_trials=50)
    assert res.severity is Severity.FAIL
