"""Honesty pre-gate in the promotion funnel — a research survivor must clear the
anti-self-deception battery (Lo / PSR / MinTRL / Harvey-Liu) on its own OOS return
stream BEFORE the expensive execution gate runs.

Default is ``require_honesty=True`` (G1.3). Most cases stay NautilusEngine-free by
rejecting at honesty (or research) before e2e; the explicit-off survivor case stubs
``NautilusEngine`` so the opt-out path stays hermetic. Honesty *statistics* live in
``test_stats`` / ``test_honesty_report``; here we only assert ``promote`` wiring.
"""

from __future__ import annotations

import sys
import types

import numpy as np
import pandas as pd

import quant.experiment.promotion as promotion
from quant.experiment.promotion import Candidate, promote
from quant.experiment.stats import HonestyReport
from quant.strategy.base import Signal, Strategy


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


def _stub_report(significant: bool) -> HonestyReport:
    return HonestyReport(
        n_obs=250,
        observed_years=1.0,
        naive_sharpe=0.5,
        lo_sharpe=0.45,
        psr=0.9 if not significant else 0.99,
        required_years=2.0,
        haircut_ratio=1.0,
        surviving_sharpe=0.5,
        significant=significant,
    )


def test_honesty_gate_blocks_research_survivor_before_execution(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # ``_always_long`` passes the research gate; the honesty pre-gate then rejects it, so
    # the e2e gate never runs (execution is None) and NautilusEngine is never imported.
    # Default is require_honesty=True (G1.3) — no explicit flag needed.
    captured: dict[str, object] = {}

    def fake(returns, *, n_trials, periods_per_year, prob):  # type: ignore[no-untyped-def]
        captured["called"] = True
        captured["returns"] = returns
        return _stub_report(significant=False)

    monkeypatch.setattr(promotion, "honesty_report", fake)
    res = promote(
        [_candidate("good", _always_long)],
        ledger_root=tmp_path,
        n_trials=1,
    )
    r = res[0]
    assert captured.get("called") is True  # honesty was consulted on the survivor
    assert isinstance(captured["returns"], pd.Series)  # it received the OOS return stream
    assert r.research.passed is True  # the research gate itself still passed
    report = r.research.detail["honesty"]
    assert isinstance(report, HonestyReport) and report.significant is False
    assert r.execution is None  # honesty blocked it before the expensive e2e gate
    assert r.confirmed is False


def test_research_reject_skips_honesty_and_execution(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # A leaky signal fails the research gate; honesty is only for *survivors*, so it is
    # never even consulted and no report is attached — and e2e is skipped as before.
    called = {"n": 0}

    def fake(*a, **k):  # type: ignore[no-untyped-def]
        called["n"] += 1
        return _stub_report(significant=False)

    monkeypatch.setattr(promotion, "honesty_report", fake)
    res = promote(
        [_candidate("leaky", _leaky)],
        ledger_root=tmp_path,
        n_trials=1,
    )
    r = res[0]
    assert called["n"] == 0  # honesty not run on a research reject
    assert r.research.passed is False
    assert "honesty" not in r.research.detail
    assert r.execution is None
    assert r.confirmed is False


def test_honesty_on_by_default_consults_survivor(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # Default (require_honesty=True): research survivors pay the honesty pre-gate cost.
    # significant=False stops before e2e so this stays hermetic without nautilus.
    called = {"n": 0}

    def fake(*a, **k):  # type: ignore[no-untyped-def]
        called["n"] += 1
        return _stub_report(significant=False)

    monkeypatch.setattr(promotion, "honesty_report", fake)
    res = promote(
        [_candidate("good", _always_long)],
        ledger_root=tmp_path,
        n_trials=1,
    )
    assert called["n"] == 1
    assert "honesty" in res[0].research.detail
    assert res[0].execution is None
    assert res[0].confirmed is False


def test_honesty_explicit_false_skips_on_survivor(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # Explicit require_honesty=False opts out on a research survivor: honesty never
    # called, e2e proceeds. Stub NautilusEngine so the test stays hermetic.
    called = {"n": 0}

    def fake(*a, **k):  # type: ignore[no-untyped-def]
        called["n"] += 1
        return _stub_report(significant=False)

    class _StubEngine:
        def __init__(self, *a, **k) -> None:  # type: ignore[no-untyped-def]
            pass

        def run(self, *a, **k):  # type: ignore[no-untyped-def]
            class _R:
                def summary(self) -> dict[str, float]:
                    return {"sharpe": 1.0}

            return _R()

    stub = types.ModuleType("quant.backtest.nautilus_engine")
    stub.NautilusEngine = _StubEngine  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "quant.backtest.nautilus_engine", stub)
    monkeypatch.setattr(promotion, "honesty_report", fake)
    res = promote(
        [_candidate("good", _always_long)],
        ledger_root=tmp_path,
        n_trials=1,
        require_honesty=False,
        commission_bps=1.0,
    )
    assert called["n"] == 0
    assert "honesty" not in res[0].research.detail
    assert res[0].execution is not None and res[0].execution.passed is True
    assert res[0].confirmed is True
