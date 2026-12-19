"""Tail gate for risk-reduction overlays (qs-32gd) -- it must be able to fail, and it must not
rescue anything that has already been searched.

Why a second gate instead of loosening the first: `overlay_net_gain_gate` asks a Sharpe question,
and for a risk-reduction overlay that question **cannot be answered** on the samples this repo
has -- every overlay's delta-Sharpe in the ledger lies in [-0.09, +0.18], while 22.6 years can
only establish >=0.455, and **establishing a delta-Sharpe of 0.18 as significant takes ~320
years** (10 trials). Yet the same overlays cut drawdowns by a lot, reproducibly (`macro_vt` cuts
SPX max drawdown from -33.7% to -19.2%, COVID -9.2% -> -4.7%). So when the claim is about the
tail, it deserves its own gate.

This file pins four things; drop any one and the gate is a back door:

1. real timing can be recognised;
2. a plan with **no timing by construction** must be judged insignificant (specificity --
   otherwise it measures "is average exposure low?");
3. it pays the **same** multiple-testing bill => a family that has already burned 6+ searches
   **cannot be rescued**;
4. the gate must be **explicitly declared** -- one cannot switch to it after the Sharpe question
   came out wrong.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.data.quality import Severity
from quant.experiment.gates import tail_gain_gate


def _bench(n: int = 1500, seed: int = 3) -> pd.Series:
    idx = pd.date_range("2015-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    r = rng.normal(0.0004, 0.011, n)
    if n > 700:
        r[600:660] = rng.normal(-0.012, 0.02, 60)  # a genuine crash
    return pd.Series(r, index=idx)


def _timed_exposure(bench: pd.Series) -> pd.Series:
    """Really cuts exposure during the crash -- has timing."""
    e = pd.Series(1.0, index=bench.index)
    e.iloc[595:665] = 0.15
    return e


def test_real_timing_is_recognised() -> None:
    b = _bench()
    e = _timed_exposure(b)
    g = tail_gain_gate((e.shift(1).fillna(0.0) * b), b, e, n_trials=1)
    assert g.severity is Severity.OK
    assert g.detail["delta_max_dd"] > 0
    assert g.detail["p_adjusted"] < 0.05


def test_a_schedule_with_no_timing_is_rejected() -> None:
    """Specificity: the same plan, misaligned, must be insignificant. Without this the gate measures
    exposure shape rather than timing."""
    b = _bench()
    mis = pd.Series(np.roll(_timed_exposure(b).to_numpy(), 700), index=b.index)
    g = tail_gain_gate((mis.shift(1).fillna(0.0) * b), b, mis, n_trials=1)
    assert g.severity is Severity.FAIL


def test_it_pays_the_same_multiple_testing_charge() -> None:
    """A family that has already been searched cannot be rescued -- which is why this is no back door."""
    b = _bench()
    e = _timed_exposure(b)
    strat = e.shift(1).fillna(0.0) * b
    one = tail_gain_gate(strat, b, e, n_trials=1)
    many = tail_gain_gate(strat, b, e, n_trials=25)
    assert one.detail["p_tail"] == pytest.approx(many.detail["p_tail"])  # same empirical p
    assert many.detail["p_adjusted"] > one.detail["p_adjusted"]
    assert many.severity is Severity.FAIL, "should not still pass after 25 searches"


def test_the_null_mean_is_positive_so_zero_is_the_wrong_reference() -> None:
    """Low exposure mechanically improves drawdown on its own, so compare against the null
    distribution, not against 0."""
    b = _bench()
    e = _timed_exposure(b)
    g = tail_gain_gate((e.shift(1).fillna(0.0) * b), b, e, n_trials=1)
    assert g.detail["null_mean"] > 0.0
    assert g.detail["resolution"] > 0.0


def test_a_short_sample_is_refused_rather_than_guessed() -> None:
    b = _bench(n=200)
    e = pd.Series(1.0, index=b.index)
    g = tail_gain_gate(b, b, e, n_trials=1)
    assert g.severity is Severity.FAIL
    assert "too few" in g.message


def test_the_claim_must_be_declared_not_fallen_back_on(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """The default is still the Sharpe criterion; without a declaration there is no tail gate, so
    one cannot switch over after answering wrong."""
    from quant.experiment.harness import run_experiment

    idx = pd.date_range("2016-01-01", periods=900, freq="B", tz="UTC")
    rng = np.random.default_rng(7)
    close = pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0004, 0.01, (len(idx), 2)), axis=0),
        index=idx,
        columns=["A", "B"],
    )

    def naked(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        c = bundle["close"]
        return pd.DataFrame(0.5, index=c.index, columns=c.columns)

    def derisked(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return naked(bundle) * 0.6

    common = dict(
        bundle={"close": close},
        family="tailclaim_probe",
        lookback=20,
        holding=5,
        n_trials=1,
        stack="overlay",
        benchmark=naked,
        use_ledger_trials=False,
        financing_rate=0.0,
    )
    default = run_experiment(derisked, ledger_root=tmp_path / "d", exp_id="sharpe_claim", **common)  # type: ignore[arg-type]
    declared = run_experiment(
        derisked,
        ledger_root=tmp_path / "t",
        exp_id="tail_claim",
        overlay_claim="tail",
        **common,  # type: ignore[arg-type]
    )
    assert {g.name for g in default.gates} & {"overlay_net_gain"}
    assert "tail_gain" not in {g.name for g in default.gates}
    assert "tail_gain" in {g.name for g in declared.gates}
    assert pd.read_parquet(tmp_path / "t" / "tail_claim.parquet").iloc[0]["overlay_claim"] == "tail"
