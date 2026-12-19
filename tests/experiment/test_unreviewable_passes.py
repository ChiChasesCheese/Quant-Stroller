"""A PASS that cannot be reviewed is not a result (qs-tuyo / qs-4hvf).

The counterfactual audit (`research/counterfactual_no_gates.py`) checked all 15 PASS rows in the
ledger: **13 have no recorded sample span, 9 have no declared benchmark**. That is, for most of
this repo's "successes" you **cannot check** whether its sample is long enough, or whether it beat
the thing it was supposed to beat.

The consequence can be named: "the raw leg beats its own overlay" is exactly why
`macro_vol_target_SPX` / `macro_vol_target_momentum` were judged REJECT, yet the same shape
passed in `macro_vol_target` (0.785 > 0.782/0.767) and `mvt_mom` (0.900 > 0.879/0.854) --
**they did not pass the gate, they bypassed it, and the bypass was merely not writing
`benchmark=`**.

The write side is now closed (an overlay without a benchmark raises outright), but **the
historical rows are still there**, and the scoreboard still presents them as results. So what is
fixed here is the read-side contract: **a PASS whose gate never ran must be displayed as
"unreviewable", not "confirmed".** Showing them silently is the second act of the same mistake as
silently skipping the gate in the first place.
"""

from __future__ import annotations

import pandas as pd

from quant.experiment.ledger import MIN_DEPLOYABLE_SHARPE, unreviewable_passes


def _led(rows: list[dict[str, object]]) -> pd.DataFrame:
    return pd.DataFrame(rows)


def test_an_overlay_pass_with_no_benchmark_is_unreviewable() -> None:
    """An overlay claims an "increment over the bare leg"; with no bare leg, that claim was never
    tested."""
    led = _led(
        [
            {
                "exp_id": "e",
                "family": "f",
                "verdict": "PASS",
                "sharpe": 0.9,
                "stack": "overlay",
                "benchmark_sharpe": None,
                "ts_n_obs": 2500,
            },
        ]
    )

    (row,) = unreviewable_passes(led).to_dict("records")

    assert row["exp_id"] == "e"
    assert "benchmark" in row["reason"]


def test_a_pass_with_no_recorded_span_is_unreviewable() -> None:
    """Gate strictness is fully determined by sample length; without the length one cannot tell
    whether this PASS holds."""
    led = _led(
        [
            {
                "exp_id": "e",
                "family": "f",
                "verdict": "PASS",
                "sharpe": 0.9,
                "stack": "alpha",
                "benchmark_sharpe": 0.5,
                "ts_n_obs": None,
            },
        ]
    )

    (row,) = unreviewable_passes(led).to_dict("records")

    assert "span" in row["reason"]


def test_a_pass_below_the_deployable_floor_is_flagged() -> None:
    """A delta-Sharpe pass does not mean the absolute level is deployable: two measured PASS rows
    have Sharpe 0.102/0.189 and passed only because the benchmark was lower (0.087)."""
    led = _led(
        [
            {
                "exp_id": "tiny",
                "family": "f",
                "verdict": "PASS",
                "sharpe": 0.102,
                "stack": "overlay",
                "benchmark_sharpe": 0.087,
                "ts_n_obs": 2500,
            },
        ]
    )

    (row,) = unreviewable_passes(led).to_dict("records")

    assert "floor" in row["reason"]
    assert MIN_DEPLOYABLE_SHARPE > 0.102


def test_a_fully_reviewable_pass_is_not_flagged() -> None:
    """This gate must be able to stay green -- a gate that is always red is no gate."""
    led = _led(
        [
            {
                "exp_id": "good",
                "family": "f",
                "verdict": "PASS",
                "sharpe": 0.9,
                "stack": "overlay",
                "benchmark_sharpe": 0.5,
                "ts_n_obs": 2500,
            },
        ]
    )

    assert unreviewable_passes(led).empty


def test_rejects_are_never_flagged() -> None:
    """Only audit rows presented as results. A REJECT missing a span is a bookkeeping issue, not
    something anyone bets on."""
    led = _led(
        [
            {
                "exp_id": "r",
                "family": "f",
                "verdict": "REJECT",
                "sharpe": 0.9,
                "stack": "overlay",
                "benchmark_sharpe": None,
                "ts_n_obs": None,
            },
        ]
    )

    assert unreviewable_passes(led).empty


def test_an_alpha_stack_pass_needs_no_benchmark() -> None:
    """The alpha stack's criterion is DSR-vs-zero and never needed a bare leg -- the overlay
    requirement must not be imposed on it."""
    led = _led(
        [
            {
                "exp_id": "a",
                "family": "f",
                "verdict": "PASS",
                "sharpe": 0.9,
                "stack": "alpha",
                "benchmark_sharpe": None,
                "ts_n_obs": 2500,
            },
        ]
    )

    assert unreviewable_passes(led).empty


def test_every_reason_is_reported_not_just_the_first() -> None:
    """A row can be missing the span, missing the benchmark and below the floor at once; reporting
    only one makes people fix once and hit it again."""
    led = _led(
        [
            {
                "exp_id": "e",
                "family": "f",
                "verdict": "PASS",
                "sharpe": 0.05,
                "stack": "overlay",
                "benchmark_sharpe": None,
                "ts_n_obs": None,
            },
        ]
    )

    (row,) = unreviewable_passes(led).to_dict("records")

    assert "benchmark" in row["reason"] and "span" in row["reason"] and "floor" in row["reason"]


def test_a_legacy_ledger_without_the_columns_does_not_crash() -> None:
    """Pre-migration rows do not even have the stack/ts_n_obs columns; a missing column means
    **cannot be reviewed**, not passed."""
    led = _led([{"exp_id": "old", "family": "f", "verdict": "PASS", "sharpe": 0.9}])

    (row,) = unreviewable_passes(led).to_dict("records")

    assert "span" in row["reason"]


def test_the_scoreboard_marks_them_rather_than_showing_a_clean_win() -> None:
    """The scoreboard is the side people read. Showing unreviewable PASS rows mixed in with real
    PASS rows is the second act of silently skipping the gate.

    The fixture explicitly declares ``arm="strategy"``: these two rows test "can the PASS be
    reviewed", whereas an undeclared overlay row does not even present a verdict after
    qs-e1nu.23 (``unreviewable`` is masked along with it -- it is a note derived from the
    suppressed claim). Without arm, this test would turn into a test of the downgrade rather
    than of the thing it claims to test.
    """
    from quant.experiment.ledger import scoreboard

    led = _led(
        [
            {
                "exp_id": "bypassed",
                "family": "fam_a",
                "verdict": "PASS",
                "sharpe": 0.9,
                "stack": "overlay",
                "arm": "strategy",
                "benchmark_sharpe": None,
                "ts_n_obs": None,
                "n_trials": 1,
            },
            {
                "exp_id": "solid",
                "family": "fam_b",
                "verdict": "PASS",
                "sharpe": 0.8,
                "stack": "overlay",
                "arm": "strategy",
                "benchmark_sharpe": 0.4,
                "ts_n_obs": 2500,
                "n_trials": 1,
            },
        ]
    )

    sb = scoreboard(led).set_index("family")

    assert bool(sb.loc["fam_a", "unreviewable"]) is True
    assert bool(sb.loc["fam_b", "unreviewable"]) is False
