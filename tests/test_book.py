"""Tests-as-spec for gating a multi-pod book (the statistical kill at the book level)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.experiment.book import BookResult, book_diversification_gate, gate_book
from quant.portfolio.allocation import AllocationResult, PodRiskLimits

# Non-triggering stop-outs: the gate_book tests isolate the *statistical* gate (is the
# blended edge real) from the stop-out (whose permanent kill-latch would otherwise
# euthanize even strong pods over a long sample — see allocate's docstring).
_NO_KILL = PodRiskLimits(derisk_drawdown=0.5, kill_drawdown=0.9)


def _stream(mu: float, sigma: float, n: int = 3024, seed: int = 0) -> pd.Series:
    idx = pd.date_range("2012-01-01", periods=n, freq="B", tz="UTC")
    return pd.Series(np.random.default_rng(seed).normal(mu, sigma, n), index=idx)


def test_gate_book_records_the_verdict_to_the_ledger(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from quant.experiment.ledger import load_ledger

    pods = {f"p{i}": _stream(0.0012, 0.008, seed=i) for i in range(3)}
    res = gate_book(
        pods, n_trials=1, window=252, limits=_NO_KILL, family="mybook", ledger_root=tmp_path
    )
    led = load_ledger(tmp_path)
    assert len(led) == 1  # the book's verdict is persisted like any experiment
    row = led.iloc[0]
    assert row["family"] == "mybook"
    assert row["verdict"] == res.verdict
    assert "gate_deflated_sharpe" in led.columns  # the book gate severities are recorded


def test_gate_book_without_ledger_root_does_not_persist(tmp_path) -> None:  # type: ignore[no-untyped-def]
    pods = {"a": _stream(0.001, 0.01, seed=1), "b": _stream(0.001, 0.01, seed=2)}
    gate_book(pods, n_trials=1, window=126, limits=_NO_KILL)  # ledger_root omitted
    assert not any(tmp_path.iterdir())  # nothing written


def test_gate_book_passes_a_real_book() -> None:
    # three strong, independent sleeves -> the blended book is a real edge
    pods = {f"p{i}": _stream(0.0012, 0.008, seed=i) for i in range(3)}
    res = gate_book(pods, n_trials=1, window=252, limits=_NO_KILL)
    assert isinstance(res, BookResult)
    assert isinstance(res.allocation, AllocationResult)
    assert res.verdict == "PASS"
    assert res.sharpe > 0.0


def test_gate_book_rejects_pure_noise() -> None:
    # zero-edge sleeves searched hard -> the deflated-Sharpe gate must reject the book
    pods = {f"n{i}": _stream(0.0, 0.01, seed=100 + i) for i in range(3)}
    res = gate_book(pods, n_trials=200, window=252, limits=_NO_KILL)
    assert res.verdict == "REJECT"
    assert any(g.name == "deflated_sharpe" and g.severity.name == "FAIL" for g in res.gates)


def test_book_diversification_gate_warns_on_redundant_sleeves() -> None:
    base = _stream(0.0008, 0.01, seed=1)
    # two (near-)identical sleeves: combining them buys no diversification
    pods = {"a": base, "b": base * 1.0}
    g = book_diversification_gate(pods)
    assert g.severity.name == "WARN"
    assert g.detail["div_ratio"] <= 1.0 + 1e-9


def test_book_diversification_gate_ok_for_independent_sleeves() -> None:
    pods = {f"p{i}": _stream(0.0010, 0.008, seed=i) for i in range(3)}
    g = book_diversification_gate(pods)
    assert g.severity.name == "OK"
    assert g.detail["div_ratio"] > 1.0


def test_gate_book_carries_the_allocation_audit() -> None:
    pods = {"a": _stream(0.0010, 0.008, seed=1), "b": _stream(0.0010, 0.008, seed=2)}
    res = gate_book(pods, n_trials=1, window=126, limits=_NO_KILL)
    # the book result exposes the per-pod weights + stop-out, not just a verdict
    assert set(res.allocation.weights.columns) == {"a", "b"}
    assert "div_ratio" in res.detail
    assert "metrics" in res.detail
    # and the book-level tail risk a central desk reads alongside the verdict
    assert res.detail["var_95"] > 0.0  # a positive loss magnitude
    assert res.detail["es_95"] >= res.detail["var_95"]  # ES is at least as deep as VaR
