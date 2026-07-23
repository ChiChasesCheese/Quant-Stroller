"""qs-1yp.18: promote execution gate supports book_e2e (XS book shape)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from unittest.mock import MagicMock

import numpy as np
import pandas as pd

from quant.experiment.book_e2e import BookE2E
from quant.experiment.promotion import BookCandidate, Candidate, promote
from quant.strategy.base import Signal, Strategy


def _uptrend_bars(n: int = 120, lo: float = 100.0, hi: float = 150.0) -> pd.DataFrame:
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


def _single_candidate(name: str) -> Candidate:
    bars = _uptrend_bars()
    close = bars.set_index("ts")[["close"]].rename(columns={"close": "X"})
    return Candidate(
        name=name,
        signal_fn=_always_long,
        strategy=_BuyHold(),
        bundle={"close": close},
        bars=bars,
        symbol="us.stock.X",
    )


def _book_candidate(name: str) -> BookCandidate:
    bars_a = _uptrend_bars(lo=100, hi=140)
    bars_b = _uptrend_bars(lo=50, hi=80)
    close = pd.DataFrame(
        {
            "A": bars_a.set_index("ts")["close"],
            "B": bars_b.set_index("ts")["close"],
        }
    )
    weights = pd.DataFrame(0.5, index=close.index, columns=["A", "B"])
    return BookCandidate(
        name=name,
        signal_fn=lambda bundle: pd.DataFrame(0.5, index=bundle["close"].index, columns=["A", "B"]),
        strategy=_BuyHold(),
        bundle={"close": close},
        bars=bars_a,
        symbol="us.stock.A",
        weights=weights,
        bars_by_code={"A": bars_a, "B": bars_b},
        market="us.stock",
    )


@dataclass
class _Res:
    verdict: str = "PASS"
    sharpe: float = 1.5
    detail: dict[str, Any] = field(default_factory=dict)
    # mirror ExperimentResult.gates — promote reads res.gates to propagate the realized_beta
    # gate (qs-kuuy.1); a faithful stub carries the field the real result always has.
    gates: list[Any] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.detail and self.verdict == "PASS":
            self.detail = {"oos_returns": pd.Series([0.01] * 50)}


def _stub_research(monkeypatch, *, verdict: str = "PASS") -> None:
    monkeypatch.setattr(
        "quant.experiment.promotion.run_experiment",
        lambda *a, **k: _Res(verdict=verdict, sharpe=1.5 if verdict == "PASS" else 0.0),
    )
    monkeypatch.setattr(
        "quant.experiment.promotion.deployability_metrics",
        lambda *a, **k: {"annual_turnover": 1.0, "decay": {"is_decaying": False}},
    )


def test_book_candidate_routes_to_book_e2e(tmp_path, monkeypatch) -> None:
    calls: dict[str, int] = {"book": 0, "single": 0}

    def fake_book_e2e_check(*a, **k):  # type: ignore[no-untyped-def]
        calls["book"] += 1
        book = MagicMock()
        book.metrics.cagr = 0.08
        book.metrics.sharpe = 1.0
        book.metrics.summary.return_value = {"sharpe": 1.0, "cagr": 0.08}
        return BookE2E(
            vector_cagr=0.10,
            e2e_cagr=0.08,
            gap_bps=-200.0,
            verdict="ok",
            book=book,
        )

    class _StubEngine:
        def __init__(self, *a, **k) -> None:
            calls["single"] += 1

        def run(self, *a, **k):  # type: ignore[no-untyped-def]
            raise AssertionError("single-symbol NautilusEngine must not run for BookCandidate")

    monkeypatch.setattr("quant.experiment.promotion.book_e2e_check", fake_book_e2e_check)
    monkeypatch.setattr("quant.backtest.nautilus_engine.NautilusEngine", _StubEngine)
    _stub_research(monkeypatch)

    res = promote(
        [_book_candidate("xs")],
        ledger_root=tmp_path,
        n_trials=1,
        require_honesty=False,
        book_warn_gap_bps=500.0,
    )
    assert calls["book"] == 1
    assert calls["single"] == 0
    r = res[0]
    assert r.execution is not None and r.execution.passed is True
    assert r.cagr_gap_bps == -200.0
    assert r.execution.detail["gap_bps"] == -200.0
    assert r.confirmed is True


def test_single_candidate_path_unchanged(tmp_path, monkeypatch) -> None:
    calls = {"book": 0}

    def boom(*a, **k):  # type: ignore[no-untyped-def]
        calls["book"] += 1
        raise AssertionError("book_e2e_check must not run for single Candidate")

    monkeypatch.setattr("quant.experiment.promotion.book_e2e_check", boom)
    _stub_research(monkeypatch, verdict="REJECT")

    res = promote(
        [_single_candidate("one")],
        ledger_root=tmp_path,
        n_trials=1,
        require_honesty=False,
    )
    assert calls["book"] == 0
    assert res[0].execution is None
    assert res[0].cagr_gap_bps is None
    assert res[0].confirmed is False


def test_book_warn_gap_fails_execution(tmp_path, monkeypatch) -> None:
    def fake_book_e2e_check(*a, **k):  # type: ignore[no-untyped-def]
        book = MagicMock()
        book.metrics.cagr = 0.05
        book.metrics.sharpe = 0.1
        book.metrics.summary.return_value = {"sharpe": 0.1, "cagr": 0.05}
        return BookE2E(
            vector_cagr=0.20,
            e2e_cagr=0.05,
            gap_bps=-1500.0,
            verdict="warn",
            book=book,
        )

    monkeypatch.setattr("quant.experiment.promotion.book_e2e_check", fake_book_e2e_check)
    _stub_research(monkeypatch)

    res = promote(
        [_book_candidate("wide")],
        ledger_root=tmp_path,
        n_trials=1,
        require_honesty=False,
        book_warn_gap_bps=200.0,
    )
    r = res[0]
    assert r.execution is not None and r.execution.passed is False
    assert r.cagr_gap_bps == -1500.0
    assert r.confirmed is False
