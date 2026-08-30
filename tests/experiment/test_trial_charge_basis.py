"""qs-ijga: the DSR charge must distinguish SELECTION from AGGREGATION.

Deflated Sharpe deflates ``max over N trials`` — the penalty exists because a winner was
*picked* out of N results. Two campaigns that both touch 154 factors are therefore charged
differently, and the repo previously had no way to say the second one:

* **selection** — 154 factors tested one at a time, the best reported. A ``max`` happened.
  ``charge_batch(154) == 154``. This stays exactly as it was (qs-ctdi's anti-launder contract).
* **aggregation** — 154 factors fed as FEATURES into one model, run once, that one result
  reported. No ``max`` over the factors ever happened, so the factor count is an input
  dimension, not a trials count. The honest charge is the hyper-parameter grid the
  synthesiser itself was searched over.

The danger is obvious and is what most of this file pins: aggregation must not become a
laundry for selection. Three teeth, all tested below:

1. it charges the hyper-parameter grid, and there is no knob to hand it a number;
2. it is only constructible for a campaign that produces ONE result — more than one
   candidate is selection by definition and is refused;
3. the feature set must be declared up front (a sha), because picking which factors to feed
   in *after* seeing their individual backtests moves the 154 selections into feature
   selection rather than removing them.
"""

from __future__ import annotations

import inspect

import pytest

from quant.experiment.battery import charge_batch, charge_synthesis

FEATURES_SHA = "a" * 40


# --------------------------------------------------- the charge itself


def test_aggregation_charges_the_hyperparameter_grid_not_the_feature_count() -> None:
    # 154 factors into one synthesiser searched over a 20-point epoch grid: the honest
    # charge is 20. Charging 154 would be deflating a max that never happened.
    assert charge_synthesis(20, n_features=154, feature_set_sha=FEATURES_SHA) == 20
    # ... and the same 154 factors tested one at a time still cost 154.
    assert charge_batch(154) == 154


def test_a_single_untuned_synthesiser_still_costs_one_trial() -> None:
    assert charge_synthesis(1, n_features=154, feature_set_sha=FEATURES_SHA) == 1


def test_no_knob_to_hand_the_charge_a_number() -> None:
    # Mirrors test_no_path_to_launder_a_large_batch_as_n_trials_1: the charge is DERIVED.
    params = inspect.signature(charge_synthesis).parameters
    assert "n_trials" not in params
    assert "honest_trials" not in params


def test_an_unsearched_grid_is_not_a_free_pass() -> None:
    with pytest.raises(ValueError, match="at least one"):
        charge_synthesis(0, n_features=154, feature_set_sha=FEATURES_SHA)


# --------------------------------------------------- tooth 2: not a laundry for selection


def test_fewer_than_two_features_is_not_aggregation() -> None:
    # One "feature" fed to a model is just a candidate — routing it here would let a
    # 1-candidate-at-a-time selection loop pay 1 per candidate forever.
    with pytest.raises(ValueError, match="two or more features"):
        charge_synthesis(20, n_features=1, feature_set_sha=FEATURES_SHA)


def test_aggregation_charge_cannot_be_cheaper_than_testing_the_features_separately_would_have_been_only_because_it_is_aggregation() -> (
    None
):
    """The charge may legitimately drop 154 -> 20; what it may not do is drop below the
    grid actually searched. Guards the arithmetic against an off-by-one 'free' first fit."""
    for grid in (1, 2, 20, 154, 500):
        assert charge_synthesis(grid, n_features=154, feature_set_sha=FEATURES_SHA) == grid


# --------------------------------------------------- tooth 3: features declared up front


def test_feature_set_must_be_declared() -> None:
    # Choosing which factors to feed in after seeing their individual backtests does not
    # remove the 154 selections, it relocates them. A declared sha is the audit hook.
    with pytest.raises(ValueError, match="declare"):
        charge_synthesis(20, n_features=154, feature_set_sha="")


def test_declared_feature_set_is_recorded_for_audit() -> None:
    """The charge is a bare int (HonestTrials is a NewType), so provenance has to live
    somewhere a reviewer can read it back — otherwise 'trust me, it was aggregation' is
    unfalsifiable."""
    from quant.experiment.battery import synthesis_provenance

    prov = synthesis_provenance(20, n_features=154, feature_set_sha=FEATURES_SHA)
    assert prov["charge_basis"] == "aggregation"
    assert prov["n_features"] == 154
    assert prov["hyperparam_grid"] == 20
    assert prov["feature_set_sha"] == FEATURES_SHA


# --------------------------------------------------- the tooth that makes it binding
#
# Everything above constrains the charge in isolation. The charge only *means* anything if
# the orchestrator refuses to apply it to a campaign that is actually a selection — a lone
# helper function is a suggestion, not a contract.


def test_a_synthesis_spec_is_only_valid_for_a_single_result() -> None:
    """Two candidates compared is a ``max`` over two results, i.e. selection, no matter how
    many features each one consumes. Charging that as aggregation is the laundry this
    ticket exists to prevent, so the batch orchestrator must refuse it outright."""
    from quant.experiment.battery import SynthesisSpec, resolve_charge

    spec = SynthesisSpec(hyperparam_grid=20, n_features=154, feature_set_sha=FEATURES_SHA)

    assert resolve_charge(1, synthesis=spec) == 20  # one synthesiser, one result → 20

    with pytest.raises(ValueError, match="single result"):
        resolve_charge(2, synthesis=spec)
    with pytest.raises(ValueError, match="single result"):
        resolve_charge(154, synthesis=spec)


def test_without_a_spec_the_charge_is_unchanged() -> None:
    """Byte-identical default: every existing caller keeps paying selection prices."""
    from quant.experiment.battery import resolve_charge

    assert resolve_charge(40) == charge_batch(40) == 40
    assert resolve_charge(40, direction_search=True) == 80
    assert resolve_charge(3, external_search=30) == 30
