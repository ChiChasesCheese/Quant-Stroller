from __future__ import annotations

import numpy as np
import pandas as pd

from quant.core.market_structure import MarketStructure, TradeMode
from quant.data.quality import Severity
from quant.experiment.gates import (
    GateResult,
    data_quality_gate,
    deflated_sharpe_gate,
    trade_mode_gate,
    truncation_invariance_gate,
)
from quant.experiment.stats import expected_max_sharpe


def _w2(rows: list[list[float]], cols: list[str]) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=len(rows), freq="D", tz="UTC")
    return pd.DataFrame(rows, index=idx, columns=cols)


def test_trade_mode_gate_fails_short_on_no_short_market() -> None:
    w = _w2([[1.0, -1.0], [1.0, -1.0]], ["A", "B"])
    g = trade_mode_gate(w, MarketStructure(allow_short=False))
    assert g.severity is Severity.FAIL
    assert g.detail["short_gross_frac"] == 0.5


def test_trade_mode_gate_ok_long_only_and_short_market() -> None:
    long_only = _w2([[1.0, 0.0], [0.0, 1.0]], ["A", "B"])
    assert trade_mode_gate(long_only, MarketStructure(allow_short=False)).severity is Severity.OK
    ls = _w2([[1.0, -1.0]], ["A", "B"])
    assert trade_mode_gate(ls, MarketStructure(allow_short=True)).severity is Severity.OK


def test_trade_mode_gate_hedge_cols_exempt() -> None:
    w = _w2([[1.0, -1.0]], ["A", "INDEX"])  # long stock A + short INDEX hedge
    cn = MarketStructure(allow_short=False)
    assert trade_mode_gate(w, cn).severity is Severity.FAIL  # INDEX short counted -> flagged
    assert trade_mode_gate(w, cn, hedge_cols=["INDEX"]).severity is Severity.OK  # hedge exempt


def test_trade_mode_gate_declared_mismatch_warns() -> None:
    ls = _w2([[1.0, -1.0]], ["A", "B"])
    g = trade_mode_gate(ls, MarketStructure(allow_short=True), declared=TradeMode.LONG_ONLY)
    assert g.severity is Severity.WARN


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


def _returns(n: int = 500, mu: float = 0.0008, seed: int = 3) -> pd.Series:
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    return pd.Series(np.random.default_rng(seed).normal(mu, 0.01, n), index=idx)


def test_deflated_sharpe_gate_defaults_to_the_null_approximation() -> None:
    r = _returns()
    g = deflated_sharpe_gate(r, n_trials=10)
    assert g.detail["trials_sr_std_source"] == "null_approx"
    assert g.detail["trials_sr_std"] == float(np.sqrt(252 / len(r)))
    assert g.detail["benchmark_sr"] == expected_max_sharpe(10, g.detail["trials_sr_std"])
    assert g.detail["n_trials"] == 10  # the effective N stays transparent


def test_deflated_sharpe_gate_uses_a_measured_trials_sr_std() -> None:
    # a measured dispersion of the family's historical Sharpes replaces the null
    # approximation: the benchmark scales with it, so a wider spread raises the bar.
    r = _returns()
    measured = 1.5  # wider than the null approx sqrt(252/500) ~ 0.71
    g = deflated_sharpe_gate(r, n_trials=10, trials_sr_std=measured)
    assert g.detail["trials_sr_std_source"] == "measured"
    assert g.detail["trials_sr_std"] == measured
    assert g.detail["benchmark_sr"] == expected_max_sharpe(10, measured)
    null = deflated_sharpe_gate(r, n_trials=10)
    assert g.detail["benchmark_sr"] > null.detail["benchmark_sr"]
    assert g.detail["prob"] < null.detail["prob"]  # higher bar -> lower P(real)
