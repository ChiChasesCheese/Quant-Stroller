"""battery (qs-pdt5) — the batch harness's correctness-by-construction spine.

Tests-as-spec: the three disasters the repo already suffered are UNCONSTRUCTIBLE, not
lint rules. Each "you cannot fabricate a pass" test is a runtime proof; the mypy-only
brands (HonestTrials/PITVerified) are exercised by the type checker, so where a static
error is the guarantee the test asserts the runtime backstop instead.
"""

from __future__ import annotations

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
)
from quant.experiment.harness import ExperimentResult


def _prov() -> Provenance:
    return Provenance(family="test_fam", code_sha="abc123", ran_at="2026-07-23T00:00:00Z")


def _exp(verdict: str = "PASS") -> ExperimentResult:
    return ExperimentResult(exp_id="e1", verdict=verdict, sharpe=1.0)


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
            research=_exp(),
        )


def test_cross_sectional_result_with_beta_constructs() -> None:
    r = CrossSectionalResult(
        name="ls_book",
        provenance=_prov(),
        honest_trials=charge_batch(10),
        verdict="PASS",
        research=_exp(),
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
        research=_exp(),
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
        name="x", provenance=_prov(), honest_trials=charge_batch(3), verdict="PASS", research=_exp()
    )
    with pytest.raises(TypeError, match="unforgeable"):
        Confirmed(result=r, _seal=object())  # type: ignore[arg-type]


def test_certify_confirmed_is_the_only_mint_and_needs_a_pass() -> None:
    passed = TimingResult(
        name="ok",
        provenance=_prov(),
        honest_trials=charge_batch(3),
        verdict="PASS",
        research=_exp(),
    )
    c = certify_confirmed(passed)
    assert isinstance(c, Confirmed) and c.name == "ok" and c._seal is _SEAL

    rejected = TimingResult(
        name="no",
        provenance=_prov(),
        honest_trials=charge_batch(3),
        verdict="REJECT",
        research=_exp("REJECT"),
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
        research=_exp(),
        realized_beta=_beta(-0.05),
    )
    c = certify_confirmed(ls)
    assert isinstance(c.result, CrossSectionalResult)
    assert c.result.realized_beta._seal is _SEAL  # provably causal-gate-minted


# --------------------------------------------------- provenance is required (no anonymous)


def test_result_requires_provenance() -> None:
    with pytest.raises(TypeError):
        TimingResult(  # type: ignore[call-arg]
            name="x", honest_trials=charge_batch(3), verdict="PASS", research=_exp()
        )


# --------------------------------------------------- report: confirmed are minted tokens


def test_batch_report_rejected_is_derived() -> None:
    passed = TimingResult(
        name="p", provenance=_prov(), honest_trials=charge_batch(2), verdict="PASS", research=_exp()
    )
    failed = TimingResult(
        name="f",
        provenance=_prov(),
        honest_trials=charge_batch(2),
        verdict="REJECT",
        research=_exp("REJECT"),
    )
    report = BatchReport(
        family="fam",
        honest_trials=charge_batch(2),
        scoreboard=(passed, failed),
        confirmed=(certify_confirmed(passed),),
    )
    assert [r.name for r in report.rejected] == ["f"]
    assert all(c._seal is _SEAL for c in report.confirmed)  # every confirmed is minted
