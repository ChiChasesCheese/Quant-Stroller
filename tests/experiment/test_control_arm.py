"""A control arm must not pass itself off as a family result (qs-armc).

Incident-driven. Auditing the 384-row ledger showed that e2e scripts habitually wrote the strategy
arm and the control arms (buy-and-hold, the un-overlaid `raw` leg, the MA200 filter) into the
**same family**, while the scoreboard takes the max Sharpe within a family. The cost is countable:

* in 8 families the "best row" was the family's own control;
* of 31 PASS rows, 7 were themselves benchmarks (`e2e_mvt_raw`, `e2e_vrp_buy_hold`,
  `..._base_ma200` ...);
* in the `macro_vol_target` / `macro_overlay` / `mvt_` / `high52w_timing` families the strategy arm
  **could not beat its own declared control**, yet all were recorded as PASS -- the idea gate of
  `high52w_timing` literally says "must beat MA200".

Deliberately **not** done: control arms still count toward the `family_history` trial charge.
Dropping them would loosen the gate, and the `family_history` contract is "never relax";
overcharging a little is the conservative direction.
"""

from __future__ import annotations

import warnings

import numpy as np
import pandas as pd
import pytest

from quant.experiment.ledger import ARM_UNDECLARED, ARMS, VERDICT_UNDECLARED, scoreboard


def _row(
    family: str, exp_id: str, sharpe: float, arm: str, verdict: str = "PASS"
) -> dict[str, object]:
    return {
        "exp_id": exp_id,
        "family": family,
        "arm": arm,
        "verdict": verdict,
        "sharpe": sharpe,
        "n_trials": 2,
        "n_trials_effective": 2,
        "n_trials_effective_scope": "local",
        "stack": "overlay",
        "market": "us.stock",
        "dsr_prob": 0.99,
    }


def test_arms_vocabulary_is_closed() -> None:
    assert ARMS == ("strategy", "control")


def test_the_control_never_becomes_the_family_headline() -> None:
    """Minimal repro of a real incident in this repo: control 0.900 beats strategy 0.879, and the
    scoreboard must report the strategy row."""
    led = pd.DataFrame(
        [
            _row("macro_vol_target", "mvt_macro_vt", 0.879, "strategy"),
            _row("macro_vol_target", "mvt_raw", 0.900, "control"),
        ]
    )
    sb = scoreboard(led)
    assert len(sb) == 1
    row = sb.iloc[0]
    assert row["sharpe"] == pytest.approx(0.879)
    assert row["control_sharpe"] == pytest.approx(0.900)
    assert row["beats_control"] is False or bool(row["beats_control"]) is False
    # All runs still count; the control arm did not vanish from the books
    assert int(row["n_runs"]) == 2


def test_a_real_improvement_reads_as_true() -> None:
    led = pd.DataFrame(
        [
            _row("vrp_multihorizon_realvol", "vrp_ewma", 1.000, "strategy"),
            _row("vrp_multihorizon_realvol", "vrp_buy_hold", 0.818, "control"),
        ]
    )
    row = scoreboard(led).iloc[0]
    assert bool(row["beats_control"]) is True


def test_no_declared_control_is_not_the_same_as_passing() -> None:
    """No declared control = nobody verified it beats doing nothing. Must be <NA>, not True."""
    led = pd.DataFrame([_row("overnight_anom_ts_etf", "on_w40", 1.167, "strategy")])
    row = scoreboard(led).iloc[0]
    assert pd.isna(row["beats_control"])
    assert pd.isna(row["control_sharpe"])


def test_a_pre_arm_row_is_still_a_candidate_when_its_claim_is_not_comparative() -> None:
    """The whole pre-arm history is not hollowed out by the tightening (qs-e1nu.23).

    An alpha verdict is "vs zero"; which arm it is does not change what that number means, so in a
    family with **no declarations at all** an undeclared alpha row is still read as a candidate.
    The tightening applies on only two criteria: the family already declares arms, or the verdict
    itself is comparative (overlay)."""
    led = pd.DataFrame(
        [
            {
                "exp_id": "legacy",
                "family": "some_alpha",
                "verdict": "PASS",
                "sharpe": 0.7,
                "n_trials": 1,
                "n_trials_effective": 1,
                "n_trials_effective_scope": "local",
            }
        ]
    )
    sb = scoreboard(led)
    assert len(sb) == 1
    assert sb.iloc[0]["sharpe"] == pytest.approx(0.7)
    assert pd.isna(sb.iloc[0]["beats_control"])


def test_a_family_with_only_a_control_still_appears_but_claims_nothing() -> None:
    """A control-only family must not vanish from the scoreboard (silently dropping rows would hide
    work already done), but it has no candidate to give a verdict on -- so the row stays and the
    claim columns are never shown (qs-e1nu.23).

    Before the tightening this row's ``sharpe`` column read 0.5, and 0.5 was a number produced by
    the **control arm**; the scoreboard's ``sharpe`` column reads as "what this direction tried
    out", and filling in the benchmark's number is exactly the impersonation qs-armc forbids. The
    control's result already has its own ``control_sharpe`` column; it need not pose as a family
    result."""
    led = pd.DataFrame([_row("probe_only_control", "ctrl", 0.5, "control", verdict="REJECT")])
    sb = scoreboard(led)
    assert list(sb["family"]) == ["probe_only_control"]
    assert pd.isna(sb.iloc[0]["sharpe"]), "no candidate arm = no result to report"
    assert sb.iloc[0]["verdict"] == VERDICT_UNDECLARED
    assert sb.iloc[0]["control_sharpe"] == pytest.approx(0.5)  # the control's number stays visible
    assert int(sb.iloc[0]["n_runs"]) == 1, "no work already done may vanish from the books"


def test_an_undeclared_row_never_impersonates_a_declared_familys_candidate() -> None:
    """The measured shape of qs-e1nu.23: the family already declares arms, so the row that never
    declared one is a stale row.

    The ``top_overlay_rig`` rerun declared four naive baselines as control, while two look-ahead
    oracle rows (the script docstring itself admits "never a result") were out of the rerun's
    reach and their arm stayed empty -- they used to be first place in the whole overlay section.
    In a family that already declares, silence is not legacy, it is stale."""
    led = pd.DataFrame(
        [
            _row("rig", "rig_naked_control", 0.610, "control", verdict="REJECT"),
            _row("rig", "rig_base_ma200", 0.490, "control", verdict="REJECT"),
            {**_row("rig", "rig_oracle", 1.010, "control", verdict="PASS"), "arm": None},
        ]
    )
    row = scoreboard(led).iloc[0]
    assert row["verdict"] == VERDICT_UNDECLARED
    assert pd.isna(row["sharpe"]), "1.010 is a stale row with an empty arm, not a family result"
    assert pd.isna(row["beats_control"]), "no candidate to compare -- False would read as 'lost'"
    assert int(row["n_runs"]) == 3


def test_an_undeclared_overlay_row_cannot_carry_a_comparative_claim() -> None:
    """The shape of ``top_cn_issuance``: all six arm values empty, top row is its own control arm.

    An overlay PASS means "earned an extra delta-Sharpe over the bare leg". A row that does not say
    which side it is on cannot support that claim -- and ``benchmark_sharpe`` cannot tell:
    the rig also writes ``benchmark=`` for the control arm, and ``top_cn_issuance_base_voltarget``
    is exactly a control arm that has a benchmark recorded and took the PASS."""
    led = pd.DataFrame(
        [
            {**_row("iss", "iss_base_voltarget", 0.447, "control", verdict="PASS"), "arm": None},
            {**_row("iss", "iss_derisk_1", 0.403, "strategy", verdict="REJECT"), "arm": None},
        ]
    )
    row = scoreboard(led).iloc[0]
    assert row["arm"] == ARM_UNDECLARED
    assert row["verdict"] == VERDICT_UNDECLARED


def test_the_board_says_whose_number_the_headline_is() -> None:
    """A reader should not need the logs to know whether the top row is a declared candidate."""
    led = pd.DataFrame(
        [
            _row("declared", "d_strat", 0.9, "strategy"),
            {**_row("legacy_alpha", "l1", 0.7, "strategy"), "arm": None, "stack": "alpha"},
        ]
    )
    sb = scoreboard(led).set_index("family")
    assert sb.loc["declared", "arm"] == "strategy"
    assert sb.loc["legacy_alpha", "arm"] == ARM_UNDECLARED
    assert ARM_UNDECLARED not in ARMS, (
        "'undeclared' is a projection rendering, not a declarable arm"
    )


def test_the_demotion_survives_whatever_dtype_the_ledger_happens_to_have() -> None:
    """The masked column's dtype is decided by the **data**: a ledger where every row records
    ``deployable`` yields a numpy bool column, and writing ``pd.NA`` into a numpy bool is a
    FutureWarning in pandas 2 and will raise in future. This pins that the mask goes through
    ``Series.where`` (normal upcasting), not an in-place ``.loc`` assignment."""
    led = pd.DataFrame(
        [
            {**_row("fam", "a", 0.5, "control"), "deployable": True},
            {**_row("fam", "b", 0.4, "control"), "deployable": False},
        ]
    )
    assert led["deployable"].dtype == bool  # the fixture really gives a numpy bool column
    with warnings.catch_warnings():
        warnings.simplefilter("error", FutureWarning)
        row = scoreboard(led).iloc[0]
    assert row["verdict"] == VERDICT_UNDECLARED
    assert row["deployable"] is pd.NA, "a masked deployable must be <NA>, not nan"


def test_the_demotion_never_shrinks_the_honest_n() -> None:
    """**Never relax**: demotion happens only on the projection side; cumulative charging must not
    drop a cent (ADR-0004: touch the projection, not the log)."""
    rows = [
        {**_row("rig", "rig_ctrl", 0.61, "control", verdict="REJECT"), "n_trials_effective": 30},
        {**_row("rig", "rig_stale", 1.01, "control", verdict="PASS"), "arm": None},
    ]
    rows[1]["n_trials_effective"] = 10
    row = scoreboard(pd.DataFrame(rows)).iloc[0]
    assert row["verdict"] == VERDICT_UNDECLARED  # the demotion really happened
    assert int(row["cum_trials"]) == 30, "cum_trials is the honest N; demotion must not shrink it"
    assert int(row["n_runs"]) == 2, "both searches did happen"


def test_the_demotion_takes_the_commentary_on_the_claim_with_it() -> None:
    """``unreviewable`` is a **claim derived from the masked row** and must not stay behind
    (qs-e1nu.23).

    ``True`` says "this PASS cannot be reviewed", and ``False`` is worse -- it says "this row is
    fine". Both talk about a row already judged "not to be taken as this direction's result", and a
    reader would think that row still has a verdict to discuss.
    """
    # This row is both an undeclared overlay (gets demoted) and lacks benchmark/span (would be
    # flagged red by unreviewable).
    stale = {**_row("rig", "rig_oracle", 1.01, "control", verdict="PASS"), "arm": None}
    demoted = scoreboard(pd.DataFrame([stale])).iloc[0]
    assert demoted["verdict"] == VERDICT_UNDECLARED
    assert demoted["unreviewable"] is pd.NA, (
        "claim columns all masked, yet a comment on the claim remains"
    )

    # Positive control: a declared candidate is still flagged red -- the mask targets only the
    # demoted row, with no collateral damage.
    declared = {**stale, "arm": "strategy"}
    kept = scoreboard(pd.DataFrame([declared])).iloc[0]
    assert kept["verdict"] == "PASS"
    assert bool(kept["unreviewable"]) is True


def test_a_candidate_pool_with_no_comparable_score_still_gets_its_line() -> None:
    """The tightening moved ``idxmax`` onto a subset, so "no candidate row has a sharpe" became
    reachable for the first time (qs-e1nu.23).

    An all-NA ``idxmax`` returns NaN, ``df.loc[[nan]]`` raises ``KeyError``, along with the
    ``FutureWarning`` pandas promises to turn into a raise. Unreachable through the harness (every
    row records a real sharpe), but ``union_by_name`` reads an old parquet with a missing column as
    NULL. The family must still appear as usual, and must never borrow a non-candidate row's score
    because of it.
    """
    led = pd.DataFrame(
        [
            {**_row("fam", "cand", 0.0, "strategy", verdict="REJECT"), "sharpe": None},
            _row("fam", "stale", 0.7, "control", verdict="PASS"),
        ]
    )
    with warnings.catch_warnings():
        warnings.simplefilter("error", FutureWarning)
        sb = scoreboard(led)
    assert list(sb["family"]) == ["fam"]
    row = sb.iloc[0]
    assert pd.isna(row["sharpe"]), (
        "a candidate with no score has no score; never borrow the control's 0.7"
    )
    assert row["verdict"] == "REJECT", "it has a candidate, just unscored -- not 'undeclared'"
    assert row["control_sharpe"] == pytest.approx(0.7)


def test_control_arms_still_pay_the_multiple_testing_charge(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Never relax: control arms still count toward family_history's cumulative trial charge."""
    from quant.experiment.harness import run_experiment
    from quant.experiment.ledger import family_history

    idx = pd.date_range("2018-01-01", periods=600, freq="B", tz="UTC")
    rng = np.random.default_rng(3)
    close = pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0003, 0.01, (len(idx), 3)), axis=0),
        index=idx,
        columns=["A", "B", "C"],
    )

    def flat(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        c = bundle["close"]
        return pd.DataFrame(1.0 / c.shape[1], index=c.index, columns=c.columns)

    run_experiment(
        flat,
        {"close": close},
        family="armcharge",
        lookback=20,
        holding=5,
        n_trials=4,
        ledger_root=tmp_path,
        arm="control",
        exp_id="armcharge_ctrl",
    )
    prior, _ = family_history(tmp_path, "armcharge")
    assert prior == 4, "a control arm must still be charged as search"
