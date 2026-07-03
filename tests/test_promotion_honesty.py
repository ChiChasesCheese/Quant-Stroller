"""Honesty pre-gate in the promotion funnel — a research survivor must clear the
anti-self-deception battery (Lo / PSR / MinTRL / Harvey-Liu) on its own OOS return
stream BEFORE the expensive execution gate runs.

These tests are deliberately NautilusEngine-free: every case is designed so the
honesty pre-gate (or the research gate) rejects first, so the e2e gate is never
reached and ``nautilus_trader`` is never imported. That is exactly the feature —
stop a false survivor before paying for execution. The honesty *statistics* are
tested in ``test_stats.py``; here we test only that ``promote`` wires them in as a
pre-gate, so we monkeypatch ``honesty_report`` to pin the verdict deterministically.
"""

from __future__ import annotations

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
        require_honesty=True,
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
        require_honesty=True,
    )
    r = res[0]
    assert called["n"] == 0  # honesty not run on a research reject
    assert r.research.passed is False
    assert "honesty" not in r.research.detail
    assert r.execution is None
    assert r.confirmed is False


def test_honesty_off_by_default_is_not_consulted(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # Default (require_honesty=False): the honesty pre-gate is inert — never called and no
    # report attached. Uses a leaky signal so the research gate rejects first and the e2e
    # gate (nautilus) is never reached, keeping this test standalone.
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
    assert called["n"] == 0
    assert "honesty" not in r.research.detail
    assert r.confirmed is False
