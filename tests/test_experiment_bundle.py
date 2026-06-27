from __future__ import annotations

import numpy as np
import pandas as pd

from quant.experiment.harness import run_experiment


def _panel(n=600, cols=6, seed=0) -> pd.DataFrame:
    idx = pd.date_range("2018-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0003, 0.01, (n, cols)), axis=0),
        index=idx, columns=[f"S{i}" for i in range(cols)],
    )


def value_signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    # long the cheapest (highest earnings_yield) — uses a fundamental panel, causal
    ey = bundle["earnings_yield"]
    top = ey.rank(axis=1, ascending=False) <= 2
    w = top.astype(float)
    return w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


def leaky_fundamental_signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    ey = bundle["earnings_yield"].shift(-1)  # peeks at next-day fundamental
    top = ey.rank(axis=1, ascending=False) <= 2
    w = top.astype(float)
    return w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


def _ey(close: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame(
        np.random.default_rng(1).normal(0.05, 0.02, close.shape),
        index=close.index, columns=close.columns,
    )


def test_bundle_with_fundamentals_runs(tmp_path) -> None:  # type: ignore[no-untyped-def]
    close = _panel()
    res = run_experiment(
        value_signal, {"close": close, "earnings_yield": _ey(close)},
        family="value", lookback=1, holding=21, n_trials=3, ledger_root=tmp_path,
    )
    assert res.verdict in {"PASS", "REJECT"}


def test_truncation_gate_catches_fundamental_lookahead(tmp_path) -> None:  # type: ignore[no-untyped-def]
    close = _panel()
    res = run_experiment(
        leaky_fundamental_signal, {"close": close, "earnings_yield": _ey(close)},
        family="value", lookback=1, holding=21, n_trials=3, ledger_root=tmp_path,
    )
    assert res.verdict == "REJECT"
    assert any(
        g.name == "truncation_invariance" and g.severity.value == "fail" for g in res.gates
    )
