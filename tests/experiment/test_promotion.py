"""Dual-gate promotion: confirmed only if research (vectorized) AND execution (e2e) pass."""

from __future__ import annotations

import importlib.util

import numpy as np
import pandas as pd
import pytest

from quant.core.audit import GateResult
from quant.experiment.battery import RealizedBetaReport, measure_realized_beta
from quant.experiment.promotion import Candidate, confirmed, promote
from quant.strategy.base import Signal, Strategy

# Only the e2e-gate tests need NautilusTrader; the research-reject path must run without it
# (promote() must not import nautilus until a candidate actually survives the research gate).
requires_nautilus = pytest.mark.skipif(
    importlib.util.find_spec("nautilus_trader") is None, reason="nautilus_trader not installed"
)


def _uptrend_bars(n: int = 300, lo: float = 100.0, hi: float = 200.0) -> pd.DataFrame:
    idx = pd.date_range("2021-01-01", periods=n, freq="D", tz="UTC")
    px = np.linspace(lo, hi, n)
    return pd.DataFrame(
        {"ts": idx, "open": px, "high": px * 1.001, "low": px * 0.999, "close": px, "volume": 1e6}
    )


class _BuyHold(Strategy):
    name = "buyhold"

    def signals(self, bars: pd.DataFrame) -> Signal:
        entries = pd.Series(False, index=bars.index)
        entries.iloc[1] = True
        return Signal(long_entries=entries, long_exits=pd.Series(False, index=bars.index))


def _always_long(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    c = bundle["close"]
    return pd.DataFrame(1.0, index=c.index, columns=c.columns)


def _leaky(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    # peeks one bar ahead -> fails the truncation-invariance gate (deterministic REJECT)
    c = bundle["close"]
    return (c.shift(-1) > c).astype(float)


def _candidate(name: str, signal_fn) -> Candidate:  # type: ignore[no-untyped-def]
    bars = _uptrend_bars()
    close = bars.set_index("ts")[["close"]].rename(columns={"close": "X"})
    return Candidate(
        name=name,
        signal_fn=signal_fn,
        strategy=_BuyHold(),
        bundle={"close": close},
        bars=bars,
        symbol="us.stock.X",
    )


@requires_nautilus
def test_confirms_when_both_gates_pass(tmp_path) -> None:  # type: ignore[no-untyped-def]
    res = promote(
        [_candidate("good", _always_long)],
        ledger_root=tmp_path,
        n_trials=1,
        commission_bps=1.0,
        require_honesty=False,  # isolate dual-gate; honesty default-on covered in test_promotion_honesty
    )
    assert len(res) == 1
    r = res[0]
    assert r.research.passed is True
    assert r.execution is not None and r.execution.passed is True
    assert r.confirmed is True
    assert confirmed(res) == [r]
    # F4 deployability metrics are attached (turnover + decay always; capacity if volume present).
    assert "annual_turnover" in r.deployability
    assert "is_decaying" in r.deployability["decay"]


def test_skips_execution_when_research_rejects(tmp_path) -> None:  # type: ignore[no-untyped-def]
    res = promote(
        [_candidate("leaky", _leaky)],
        ledger_root=tmp_path,
        n_trials=1,
        commission_bps=1.0,
    )
    r = res[0]
    assert r.research.passed is False  # truncation gate fails on lookahead
    assert r.execution is None  # e2e gate skipped — no point paying for it
    assert r.confirmed is False
    assert confirmed(res) == []


def test_propagates_realized_beta_gate_into_research_detail(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # qs-kuuy.1: promote must carry the causal realized_beta gate out through the collapsed
    # research outcome so the batch harness can read it. Propagation happens BEFORE the
    # research-reject early exit, so even a rejected book carries its beta gate — and this
    # path needs no nautilus (never reaches the execution gate).
    res = promote([_candidate("leaky", _leaky)], ledger_root=tmp_path, n_trials=1)
    r = res[0]
    assert r.research.passed is False  # rejected, yet still propagated
    gate = r.research.detail["realized_beta_gate"]
    assert isinstance(gate, GateResult) and gate.name == "realized_beta"
    # single-symbol timing book → no cross-sectional market → gate reports ineligible
    assert gate.detail["eligible"] is False


def test_promoted_beta_gate_feeds_battery_measure_realized_beta(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # The seam that unblocks run_batch: the exact gate object promote stashes is consumable by
    # battery.measure_realized_beta with NO key remapping, minting a sealed RealizedBetaReport.
    res = promote([_candidate("leaky", _leaky)], ledger_root=tmp_path, n_trials=1)
    gate = res[0].research.detail["realized_beta_gate"]
    report = measure_realized_beta(gate)
    assert isinstance(report, RealizedBetaReport)
    assert report.eligible is False and report.window == 126  # keys aligned to the real gate


@requires_nautilus
def test_rejects_when_execution_below_threshold(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # research passes, but the execution gate's Sharpe bar is set impossibly high
    # -> execution fails independently -> not confirmed (true AND false).
    res = promote(
        [_candidate("good", _always_long)],
        ledger_root=tmp_path,
        n_trials=1,
        commission_bps=1.0,
        execution_min_sharpe=1e9,
        require_honesty=False,  # isolate execution gate from honesty pre-gate
    )
    r = res[0]
    assert r.research.passed is True
    assert r.execution is not None and r.execution.passed is False
    assert r.confirmed is False
