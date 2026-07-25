"""survivors_to_candidates (qs-7mm6) — screen_pool PASS rows → dual-gate Candidates."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.experiment.batch_adapt import candidate_content_id, survivors_to_candidates
from quant.experiment.battery import HonestTrials, charge_batch
from quant.experiment.promotion import BookCandidate, Candidate
from quant.experiment.screen import ScreenReport, ScreenResult


def _result(name: str, verdict: str = "PASS") -> ScreenResult:
    return ScreenResult(
        exp_id=f"scr_us_{name}",
        name=name,
        family="test_fam",
        verdict=verdict,
        sharpe=1.0 if verdict == "PASS" else 0.0,
        rank_ic=0.05,
        direction="long",
        honest_trials=charge_batch(1),
    )


def _fake_screen_report(
    pass_names: list[str], *, reject_names: list[str] | None = None
) -> ScreenReport:
    scored = [_result(n, "PASS") for n in pass_names]
    scored += [_result(n, "REJECT") for n in (reject_names or [])]
    return ScreenReport(
        market="us.stock",
        honest_trials=HonestTrials(len(scored) or 1),
        scored=tuple(scored),
        skipped=(),
    )


def _bundle(n_names: int = 3, n_days: int = 40) -> dict[str, pd.DataFrame]:
    idx = pd.date_range("2021-01-01", periods=n_days, freq="D", tz="UTC")
    cols = [f"S{i}" for i in range(n_names)]
    close = pd.DataFrame(
        100.0 + np.arange(n_days)[:, None] * 0.1 + np.arange(n_names),
        index=idx,
        columns=cols,
    )
    return {"close": close}


def _weights(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    c = bundle["close"]
    return pd.DataFrame(1.0 / c.shape[1], index=c.index, columns=c.columns)


def test_survivors_to_candidates_maps_pass_rows() -> None:
    report = _fake_screen_report(pass_names=["mom12"])
    bundle = _bundle()
    cands = survivors_to_candidates(
        report,
        family="test_fam",
        stack="alpha",
        weights_by_name={"mom12": _weights(bundle)},
        bundle=bundle,
    )
    assert len(cands) == 1
    assert isinstance(cands[0], Candidate)
    assert cands[0].name == "mom12"


def test_empty_survivors_yield_empty_list() -> None:
    report = _fake_screen_report(pass_names=[], reject_names=["noise"])
    assert survivors_to_candidates(report, family="test_fam") == []


def test_rejects_are_not_adapted() -> None:
    report = _fake_screen_report(pass_names=["good"], reject_names=["bad"])
    bundle = _bundle()
    cands = survivors_to_candidates(
        report,
        family="test_fam",
        weights_by_name={"good": _weights(bundle)},
        bundle=bundle,
    )
    assert [c.name for c in cands] == ["good"]


def test_stack_book_yields_book_candidate() -> None:
    report = _fake_screen_report(pass_names=["xs_mom"])
    bundle = _bundle()
    cands = survivors_to_candidates(
        report,
        family="test_fam",
        stack="book",
        weights_by_name={"xs_mom": _weights(bundle)},
        bundle=bundle,
    )
    assert len(cands) == 1
    assert isinstance(cands[0], BookCandidate)
    assert not cands[0].weights.empty


def test_content_id_idempotent() -> None:
    a = candidate_content_id(family="test_fam", name="mom12", stack="alpha")
    b = candidate_content_id(family="test_fam", name="mom12", stack="alpha")
    assert a == b and a.startswith("bat_")
    # different stack → different id (stack is part of the content key)
    assert a != candidate_content_id(family="test_fam", name="mom12", stack="book")
    # re-adapt twice → same candidate names (ledger key family_name_research)
    report = _fake_screen_report(pass_names=["mom12"])
    bundle = _bundle()
    kw = dict(
        family="test_fam",
        stack="alpha",
        weights_by_name={"mom12": _weights(bundle)},
        bundle=bundle,
    )
    once = survivors_to_candidates(report, **kw)  # type: ignore[arg-type]
    twice = survivors_to_candidates(report, **kw)  # type: ignore[arg-type]
    assert [c.name for c in once] == [c.name for c in twice]
    assert candidate_content_id(family="test_fam", name=once[0].name) == candidate_content_id(
        family="test_fam", name=twice[0].name
    )


def test_missing_weights_raise() -> None:
    report = _fake_screen_report(pass_names=["mom12"])
    with pytest.raises(ValueError, match="weights_by_name"):
        survivors_to_candidates(report, family="test_fam", bundle=_bundle())


def test_invalid_stack_raises() -> None:
    with pytest.raises(ValueError, match="stack must be"):
        candidate_content_id(family="f", name="n", stack="layer")  # forbidden glossary
