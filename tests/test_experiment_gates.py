from __future__ import annotations

import numpy as np
import pandas as pd

from quant.data.quality import Severity
from quant.experiment.gates import (
    GateResult,
    data_quality_gate,
    truncation_invariance_gate,
)


def _panel(n: int = 120, cols: int = 4, seed: int = 0) -> pd.DataFrame:
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    data = 100 * np.cumprod(1 + rng.normal(0, 0.01, (n, cols)), axis=0)
    return pd.DataFrame(data, index=idx, columns=[f"S{i}" for i in range(cols)])


def causal_signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    # rank by trailing 20d return — strictly backward-looking
    return bundle["close"].pct_change(20, fill_method=None).rank(axis=1)


def leaky_signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    # peeks one bar ahead — must be caught
    return bundle["close"].shift(-1).rank(axis=1)


def test_truncation_gate_passes_causal_signal() -> None:
    res = truncation_invariance_gate(causal_signal, {"close": _panel()})
    assert isinstance(res, GateResult)
    assert res.severity is Severity.OK


def test_truncation_gate_fails_leaky_signal() -> None:
    res = truncation_invariance_gate(leaky_signal, {"close": _panel()})
    assert res.severity is Severity.FAIL


def test_data_quality_gate_flags_uncleaned_spike() -> None:
    p = _panel()
    p.iloc[50, 0] = p.iloc[49, 0] * 5.0  # 400% jump survived cleaning
    res = data_quality_gate(p)
    assert res.severity is Severity.FAIL
    assert res.detail["n_bad"] >= 1


def test_data_quality_gate_ok_on_clean_panel() -> None:
    assert data_quality_gate(_panel()).severity is Severity.OK
