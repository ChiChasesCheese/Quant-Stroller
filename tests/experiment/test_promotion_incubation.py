"""Incubation, the third gate: backtest-confirmed (confirmed) != deployable (deployable).

Kevin Davey's Strategy Factory methodology (video-distilled, 2026-07-10) measured against the
structural gaps of this repo's gate system: purged-CV/DSR/PBO are all resampling gates and consume
no real calendar time; incubation requires that the paper track **after** the promote decision
really runs min_days and reaches the realized-Sharpe bar.
"""

from __future__ import annotations

import importlib.util

import numpy as np
import pandas as pd
import pytest

from quant.experiment.incubation import incubation_gate

requires_nautilus = pytest.mark.skipif(
    importlib.util.find_spec("nautilus_trader") is None, reason="nautilus_trader not installed"
)


def _paper_returns(days: int, daily_mean: float, seed: int = 7) -> pd.Series:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2026-01-01", periods=days, freq="D", tz="UTC")
    return pd.Series(rng.normal(daily_mean, 0.002, days), index=idx)


def test_incubation_needs_elapsed_calendar_days() -> None:
    v = incubation_gate(_paper_returns(30, 0.001), min_days=90)
    assert v.passed is False
    assert v.days_elapsed < 90
    assert v.required_days == 90
    assert "days" in v.reason


def test_incubation_passes_long_positive_track() -> None:
    v = incubation_gate(_paper_returns(120, 0.001), min_days=90, min_sharpe=0.0)
    assert v.passed is True
    assert v.days_elapsed >= 90
    assert v.sharpe > 0
    assert v.reason == ""


def test_incubation_fails_negative_realized_sharpe() -> None:
    v = incubation_gate(_paper_returns(120, -0.001), min_days=90, min_sharpe=0.0)
    assert v.passed is False
    assert "sharpe" in v.reason


def test_incubation_empty_track_fails_cleanly() -> None:
    v = incubation_gate(pd.Series(dtype=float), min_days=90)
    assert v.passed is False
    assert v.days_elapsed == 0


@requires_nautilus
def test_promote_deployable_requires_incubation(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from quant.experiment.promotion import promote
    from tests.experiment.test_promotion import _always_long, _candidate

    # without an incubation track: confirmed can be True, deployable stays False
    res = promote(
        [_candidate("good", _always_long)],
        ledger_root=tmp_path,
        n_trials=1,
        commission_bps=1.0,
        require_honesty=False,  # isolate incubation; honesty default-on in test_promotion_honesty
    )[0]
    assert res.confirmed is True
    assert res.incubation is None
    assert res.deployable is False

    # with a long healthy paper track: deployable flips on
    res2 = promote(
        [_candidate("good", _always_long)],
        ledger_root=tmp_path,
        n_trials=1,
        commission_bps=1.0,
        require_honesty=False,
        incubation_returns={"good": _paper_returns(120, 0.001)},
    )[0]
    assert res2.confirmed is True
    assert res2.incubation is not None and res2.incubation.passed is True
    assert res2.deployable is True

    # with a too-short track: confirmed but NOT deployable — the gate consumes real time
    res3 = promote(
        [_candidate("good", _always_long)],
        ledger_root=tmp_path,
        n_trials=1,
        commission_bps=1.0,
        require_honesty=False,
        incubation_returns={"good": _paper_returns(20, 0.001)},
    )[0]
    assert res3.confirmed is True
    assert res3.incubation is not None and res3.incubation.passed is False
    assert res3.deployable is False
