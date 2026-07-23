"""battery (qs-pdt5) — the batch harness's correctness-by-construction spine.

Tests-as-spec: the three disasters the repo already suffered are UNCONSTRUCTIBLE, not
lint rules. Each "you cannot fabricate a pass" test is a runtime proof; the mypy-only
brands (HonestTrials/PITVerified) are exercised by the type checker, so where a static
error is the guarantee the test asserts the runtime backstop instead.
"""

from __future__ import annotations

import importlib.util

import numpy as np
import pandas as pd
import pytest

from quant.core.audit import GateResult, Severity
from quant.experiment.battery import (
    _SEAL,
    BatchReport,
    Confirmed,
    CrossSectionalResult,
    Provenance,
    RealizedBetaReport,
    TimingResult,
    _Seal,
    certify_confirmed,
    charge_batch,
    measure_realized_beta,
    run_batch,
)
from quant.experiment.promotion import Candidate, GateOutcome, PromotionResult
from quant.strategy.base import Signal, Strategy

requires_nautilus = pytest.mark.skipif(
    importlib.util.find_spec("nautilus_trader") is None, reason="nautilus_trader not installed"
)


def _prov() -> Provenance:
    return Provenance(family="test_fam", code_sha="abc123", ran_at="2026-07-23T00:00:00Z")


def _promo(verdict: str = "PASS") -> PromotionResult:
    # Dual-gate evidence a battery result carries. confirmed mirrors verdict for these unit
    # tests (run_batch derives verdict FROM confirmed; here we set the evidence directly).
    passed = verdict == "PASS"
    return PromotionResult(
        name="e1",
        research=GateOutcome(passed, 1.0, {"verdict": verdict}),
        execution=GateOutcome(passed, 1.0, {}) if passed else None,
        confirmed=passed,
    )


def _beta_gate(beta: float = -0.35, *, eligible: bool = True) -> GateResult:
    # Mirror the exact detail keys quant.experiment.gates.realized_beta_gate emits
    # (realized_beta / window / eligible) — this is a contract fixture, not an invented shape.
    return GateResult(
        name="realized_beta",
        severity=Severity.WARN if abs(beta) > 0.15 else Severity.OK,
        message=f"realized beta {beta}",
        detail={"realized_beta": beta, "window": 126, "eligible": eligible, "threshold": 0.15},
    )


def _beta(beta: float = -0.35) -> RealizedBetaReport:
    return measure_realized_beta(_beta_gate(beta))


# --------------------------------------------------- disaster 1: DSR under-charge (qs-ctdi)


def test_honest_trials_is_derived_from_batch_size() -> None:
    assert charge_batch(40) == 40
    assert charge_batch(40, direction_search=True) == 80  # sign searched both ways → x2


def test_empty_batch_cannot_charge_dsr() -> None:
    with pytest.raises(ValueError, match="nothing to charge"):
        charge_batch(0)


def test_no_path_to_launder_a_large_batch_as_n_trials_1() -> None:
    # charge_batch is the ONLY producer of HonestTrials, and it derives from the count —
    # there is no argument through which a caller supplies the trials number.
    import inspect

    params = inspect.signature(charge_batch).parameters
    assert "n_trials" not in params  # a caller literally cannot pass one
    assert charge_batch(40) == 40 and charge_batch(1) == 1  # count → charge, no override


# --------------------------------------------------- disaster 2: unreported short-beta (qs-jms)


def test_cross_sectional_result_requires_realized_beta() -> None:
    # the type has no default and no None for realized_beta — omitting it is a TypeError.
    with pytest.raises(TypeError):
        CrossSectionalResult(  # type: ignore[call-arg]
            name="ls_book",
            provenance=_prov(),
            honest_trials=charge_batch(10),
            verdict="PASS",
            promotion=_promo(),
        )


def test_cross_sectional_result_with_beta_constructs() -> None:
    r = CrossSectionalResult(
        name="ls_book",
        provenance=_prov(),
        honest_trials=charge_batch(10),
        verdict="PASS",
        promotion=_promo(),
        realized_beta=_beta(-0.35),
    )
    assert r.realized_beta.beta == -0.35 and r.realized_beta.eligible


def test_timing_result_has_no_beta_slot_to_leave_empty() -> None:
    # a single-asset timing book: 'missing beta' is not even sayable (no such field).
    t = TimingResult(
        name="timer",
        provenance=_prov(),
        honest_trials=charge_batch(5),
        verdict="PASS",
        promotion=_promo(),
    )
    assert not hasattr(t, "realized_beta")


# --------------------------------------------------- realized-beta report is unforgeable


def test_realized_beta_report_cannot_be_fabricated() -> None:
    with pytest.raises(TypeError, match="minted only by measure_realized_beta"):
        RealizedBetaReport(beta=0.0, window=126, eligible=True, severity="ok", _seal=object())  # type: ignore[arg-type]


def test_a_fresh_seal_instance_is_not_the_mint() -> None:
    # even a real _Seal, freshly built, is rejected — only the singleton _SEAL mints.
    with pytest.raises(TypeError):
        _Seal(object())  # cannot even instantiate a second _Seal


def test_measure_realized_beta_is_the_only_mint() -> None:
    rb = measure_realized_beta(_beta_gate(-0.42))
    assert rb.beta == -0.42 and rb._seal is _SEAL


# --------------------------------------------------- disaster 3: fabricated pass (confirmed)


def test_confirmed_cannot_be_forged() -> None:
    r = TimingResult(
        name="x",
        provenance=_prov(),
        honest_trials=charge_batch(3),
        verdict="PASS",
        promotion=_promo(),
    )
    with pytest.raises(TypeError, match="unforgeable"):
        Confirmed(result=r, _seal=object())  # type: ignore[arg-type]


def test_certify_confirmed_is_the_only_mint_and_needs_a_pass() -> None:
    passed = TimingResult(
        name="ok",
        provenance=_prov(),
        honest_trials=charge_batch(3),
        verdict="PASS",
        promotion=_promo(),
    )
    c = certify_confirmed(passed)
    assert isinstance(c, Confirmed) and c.name == "ok" and c._seal is _SEAL

    rejected = TimingResult(
        name="no",
        provenance=_prov(),
        honest_trials=charge_batch(3),
        verdict="REJECT",
        promotion=_promo("REJECT"),
    )
    with pytest.raises(ValueError, match="verdict is 'REJECT'"):
        certify_confirmed(rejected)


def test_confirmed_ls_book_always_carries_its_causal_beta() -> None:
    # the whole point composed: a Confirmed cross-sectional book cannot exist without a
    # realized-beta report (required field) minted by the causal gate.
    ls = CrossSectionalResult(
        name="ls",
        provenance=_prov(),
        honest_trials=charge_batch(20),
        verdict="PASS",
        promotion=_promo(),
        realized_beta=_beta(-0.05),
    )
    c = certify_confirmed(ls)
    assert isinstance(c.result, CrossSectionalResult)
    assert c.result.realized_beta._seal is _SEAL  # provably causal-gate-minted


# --------------------------------------------------- provenance is required (no anonymous)


def test_result_requires_provenance() -> None:
    with pytest.raises(TypeError):
        TimingResult(  # type: ignore[call-arg]
            name="x", honest_trials=charge_batch(3), verdict="PASS", promotion=_promo()
        )


# --------------------------------------------------- report: confirmed are minted tokens


def test_batch_report_rejected_is_derived() -> None:
    passed = TimingResult(
        name="p",
        provenance=_prov(),
        honest_trials=charge_batch(2),
        verdict="PASS",
        promotion=_promo(),
    )
    failed = TimingResult(
        name="f",
        provenance=_prov(),
        honest_trials=charge_batch(2),
        verdict="REJECT",
        promotion=_promo("REJECT"),
    )
    report = BatchReport(
        family="fam",
        honest_trials=charge_batch(2),
        scoreboard=(passed, failed),
        confirmed=(certify_confirmed(passed),),
    )
    assert [r.name for r in report.rejected] == ["f"]
    assert all(c._seal is _SEAL for c in report.confirmed)  # every confirmed is minted


# --------------------------------------------------- run_batch: the composition end-to-end


def _uptrend_bars(n: int = 300) -> pd.DataFrame:
    idx = pd.date_range("2021-01-01", periods=n, freq="D", tz="UTC")
    px = np.linspace(100.0, 200.0, n)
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
    c = bundle["close"]  # peeks one bar ahead -> deterministic research REJECT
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


def test_run_batch_charges_honest_batch_trials_and_stamps_provenance(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Two candidates → the WHOLE campaign is charged HonestTrials=2 (not 1 each), and every
    # scoreboard row carries provenance + the same batch charge. Reject path → no nautilus.
    report = run_batch(
        [_candidate("a", _leaky), _candidate("b", _leaky)],
        family="unit_batch",
        ledger_root=tmp_path,
    )
    assert isinstance(report, BatchReport)
    assert report.honest_trials == 2 == charge_batch(2)  # honest batch DSR, derived
    assert len(report.scoreboard) == 2
    assert all(isinstance(s, TimingResult) for s in report.scoreboard)  # single-asset
    assert all(s.honest_trials == 2 for s in report.scoreboard)
    assert all(
        s.provenance.family == "unit_batch" and s.provenance.code_sha for s in report.scoreboard
    )


def test_run_batch_rejects_flow_to_scoreboard_not_confirmed(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # A leaky (lookahead) candidate fails the research gate → REJECT on the scoreboard, and
    # NOT in confirmed (which are minted tokens, never fabricated flags).
    report = run_batch([_candidate("leaky", _leaky)], family="unit_batch", ledger_root=tmp_path)
    assert report.confirmed == ()
    assert [s.verdict for s in report.scoreboard] == ["REJECT"]
    assert [r.name for r in report.rejected] == ["leaky"]


def test_run_batch_direction_search_doubles_the_charge(tmp_path) -> None:  # type: ignore[no-untyped-def]
    report = run_batch(
        [_candidate("a", _leaky)],
        family="unit_batch",
        ledger_root=tmp_path,
        direction_search=True,
    )
    assert report.honest_trials == 2  # 1 candidate x2 (sign searched both ways)


@requires_nautilus
def test_run_batch_confirmed_are_minted_tokens(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # A survivor of BOTH gates appears in confirmed as a sealed Confirmed token; run_batch
    # is the only path that mints it here (no caller-set confirmed=True).
    report = run_batch(
        [_candidate("good", _always_long)],
        family="unit_batch",
        ledger_root=tmp_path,
        commission_bps=1.0,
        require_honesty=False,
    )
    assert len(report.confirmed) == 1
    c = report.confirmed[0]
    assert isinstance(c, Confirmed) and c.name == "good" and c._seal is _SEAL
    assert c.result.verdict == "PASS"
