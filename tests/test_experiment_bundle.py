from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.backtest.engine import VectorEngine
from quant.experiment.harness import run_experiment


def _panel(n=600, cols=6, seed=0) -> pd.DataFrame:
    idx = pd.date_range("2018-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0003, 0.01, (n, cols)), axis=0),
        index=idx,
        columns=[f"S{i}" for i in range(cols)],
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
        index=close.index,
        columns=close.columns,
    )


def test_default_engine_pins_verdict_and_sharpe(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Snapshot of the default VectorEngine simulation on a fixed-seed bundle. This
    # pins the byte-for-byte result so extracting the OOS sim behind the
    # BacktestEngine seam cannot silently change the numbers.
    close = _panel()
    res = run_experiment(
        value_signal,
        {"close": close, "earnings_yield": _ey(close)},
        family="value",
        lookback=1,
        holding=21,
        n_trials=3,
        ledger_root=tmp_path,
    )
    assert res.verdict == "REJECT"
    assert res.sharpe == pytest.approx(-1.5206790949421223)
    assert res.detail["trades"]["n_trades"] == 391.0


def test_explicit_vector_engine_matches_implicit_default(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Passing engine=VectorEngine() must reproduce the implicit default exactly,
    # proving the moved-verbatim adapter is the default's identity.
    close = _panel()
    bundle = {"close": close, "earnings_yield": _ey(close)}
    base = run_experiment(
        value_signal,
        bundle,
        family="value",
        lookback=1,
        holding=21,
        n_trials=3,
        ledger_root=tmp_path / "a",
    )
    same = run_experiment(
        value_signal,
        bundle,
        family="value",
        lookback=1,
        holding=21,
        n_trials=3,
        ledger_root=tmp_path / "b",
        engine=VectorEngine(),
    )
    assert same.verdict == base.verdict
    assert same.sharpe == base.sharpe
    assert same.detail["trades"] == base.detail["trades"]


def test_bundle_with_fundamentals_runs(tmp_path) -> None:  # type: ignore[no-untyped-def]
    close = _panel()
    res = run_experiment(
        value_signal,
        {"close": close, "earnings_yield": _ey(close)},
        family="value",
        lookback=1,
        holding=21,
        n_trials=3,
        ledger_root=tmp_path,
    )
    assert res.verdict in {"PASS", "REJECT"}


def test_truncation_gate_catches_fundamental_lookahead(tmp_path) -> None:  # type: ignore[no-untyped-def]
    close = _panel()
    res = run_experiment(
        leaky_fundamental_signal,
        {"close": close, "earnings_yield": _ey(close)},
        family="value",
        lookback=1,
        holding=21,
        n_trials=3,
        ledger_root=tmp_path,
    )
    assert res.verdict == "REJECT"
    assert any(g.name == "truncation_invariance" and g.severity.value == "fail" for g in res.gates)


def _blend(weights: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    # causal exponential smoother on the held book — a (weights, bundle) constructor
    from quant.portfolio.construction import turnover_blend

    return turnover_blend(weights, lam=0.8)


def _leaky_construct(weights: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    # peeks one bar ahead — a non-causal post-processor that must trip the gate
    return weights.shift(-1)


def test_construct_none_is_backward_compatible(tmp_path) -> None:  # type: ignore[no-untyped-def]
    close = _panel()
    bundle = {"close": close, "earnings_yield": _ey(close)}
    base = run_experiment(
        value_signal,
        bundle,
        family="value",
        lookback=1,
        holding=21,
        n_trials=3,
        ledger_root=tmp_path / "a",
    )
    same = run_experiment(
        value_signal,
        bundle,
        family="value",
        lookback=1,
        holding=21,
        n_trials=3,
        ledger_root=tmp_path / "b",
        construct=None,
    )
    assert same.verdict == base.verdict
    assert same.sharpe == base.sharpe


def test_causal_constructor_cuts_turnover(tmp_path) -> None:  # type: ignore[no-untyped-def]
    close = _panel()
    bundle = {"close": close, "earnings_yield": _ey(close)}
    raw = run_experiment(
        value_signal,
        bundle,
        family="value",
        lookback=1,
        holding=21,
        n_trials=3,
        ledger_root=tmp_path / "raw",
    )
    blended = run_experiment(
        value_signal,
        bundle,
        family="value",
        lookback=1,
        holding=21,
        n_trials=3,
        ledger_root=tmp_path / "blend",
        construct=_blend,
    )
    assert blended.verdict in {"PASS", "REJECT"}
    # turnover_blend makes the held book sticky -> positions persist over more
    # consecutive bars, so the average trade length rises (lower turnover).
    assert blended.detail["trades"]["avg_bars"] > raw.detail["trades"]["avg_bars"]


def test_leaky_constructor_fails_truncation_gate(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # The signal itself is causal; the *constructor* peeks ahead (shift(-1)). Because
    # construct is composed into effective_signal, the truncation gate validates it too.
    close = _panel()
    res = run_experiment(
        value_signal,
        {"close": close, "earnings_yield": _ey(close)},
        family="value",
        lookback=1,
        holding=21,
        n_trials=3,
        ledger_root=tmp_path,
        construct=_leaky_construct,
    )
    assert res.verdict == "REJECT"
    assert any(g.name == "truncation_invariance" and g.severity.value == "fail" for g in res.gates)
