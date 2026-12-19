"""A control arm is registered with strategy-arm identity, so the "does it beat the benchmark"
column silently becomes NaN (qs-sa5e).

After `qs-9fp2` fixed arm/benchmark, 5 families were re-judged, but the `top_*` group (attention
flow overlay) was not changed: `top_cn_issuance` has 2 PASS rows (cn.stock, ppy=242) and
`top_funding_saturation` has 2 PASS rows (crypto.spot, ppy=365). Their respective
`*_base_ma200` control arms are **still registered with strategy-arm identity**.

The consequence is not "one column fewer": `scoreboard`'s `_headline_idx` takes the row with the
highest Sharpe among `arm == "strategy"`. When a control arm is not marked `arm='control'`, it
becomes **a candidate headline inside the same family**, while `control_sharpe` turns NaN
because no control arm can be found -- so `beats_control` cannot be judged either.

The whole point of a family is "stacking this overlay beats the bare leg". When `beats_control`
is NaN, that sentence **has not been tested**, yet the board still displays it as a PASS row.
This is the other face of what `unreviewable_passes` (qs-tuyo) guards: that gate looks at
whether `benchmark_sharpe` is missing, while what is missing here is **the control arm's own
identity**; either can make a PASS row unreviewable.

The probe uses a synthetic ledger: the claim is about the **board mechanism**, not about the
specific four rows of data on fornax.

**This claim was refuted by me twice, and is worth recording in full.**

First time: the original claim was "an overlay family must be able to report its control arm's
result" -- that requires the code to **read minds**. When a control arm is registered as a
strategy arm, no information lets `scoreboard` recognize it; relabeling it is a **data** fix
(rerunning those five scripts on fornax). A claim that requires the code to do what it cannot is
not a defect claim, it is a wish.

Second time: on that basis I added a `no control arm` reason to `unreviewable_passes`, and **an
existing test knocked it back on the spot** -- the fixture of
`test_a_fully_reviewable_pass_is_not_flagged` declares `benchmark_sharpe` (the overlay gate did
run and collected a delta Sharpe), and having no control arm is **also reviewable**. My
criterion would raise a false alarm on it, and a gate that raises false alarms is widened or
bypassed after its first one.

**Conclusion: there is no code defect here.** Measuring the shape of these four rows (overlay +
PASS + no `benchmark_sharpe`), the existing `unreviewable_passes` already reports
`no benchmark (overlay gate never ran)` -- the board does **not** silently treat them as wins.
What remains is rerunning to get an honest verdict, which is a research task, not a defect.

This file therefore degrades into a **regression guard**: it pins that the arm/control mechanism
itself still works, and that the shape of those four rows really is caught by the existing
gate.
"""

from __future__ import annotations

import pandas as pd

from quant.experiment.ledger import scoreboard

_FAMILY = "probe_qs_sa5e_top_overlay"


def _rows(*, control_declared: bool) -> pd.DataFrame:
    """An overlay family: one strategy arm + one benchmark arm (*_base_ma200).

    `control_declared=False` reproduces the current state of top_* -- the benchmark arm is also
    marked strategy. The **numbers in the two cases are exactly the same**; only the identity of
    the control arm differs.
    """
    return pd.DataFrame(
        [
            {
                "exp_id": "probe_sa5e_overlay",
                "family": _FAMILY,
                "verdict": "PASS",
                "sharpe": 0.62,
                "stack": "overlay",
                "arm": "strategy",
                "ts_n_obs": 900,
                "benchmark_sharpe": 0.55,
                "n_trials": 1,
            },
            {
                "exp_id": "probe_sa5e_base_ma200",
                "family": _FAMILY,
                "verdict": "REJECT",
                "sharpe": 0.55,
                "stack": "overlay",
                "arm": "control" if control_declared else "strategy",
                "ts_n_obs": 900,
                "n_trials": 1,
            },
        ]
    )


def _headline(control_declared: bool) -> pd.Series:
    board = scoreboard(_rows(control_declared=control_declared))
    return board[board["family"] == _FAMILY].iloc[0]


def test_the_existing_gate_already_catches_this_shape() -> None:
    """These four rows are **not** silently displayed as wins -- the existing
    `unreviewable_passes` already catches them.

    This is the evidence that this ticket has no code defect: the shape is overlay + PASS + no
    `benchmark_sharpe`, and the existing gate reports `no benchmark (overlay gate never ran)`. I
    once wanted to add a `no control arm` reason on top, and an existing test refuted it -- a
    row that declares a benchmark is **also** reviewable without a control arm, and that
    criterion would raise false alarms.
    """
    from quant.experiment.ledger import unreviewable_passes

    rows = _rows(control_declared=False).drop(columns=["benchmark_sharpe"])

    flagged = unreviewable_passes(rows)

    assert len(flagged) >= 1
    assert "no benchmark" in str(flagged.iloc[0]["reason"])


def test_declaring_the_arm_fixes_it_positive_control() -> None:
    """Positive control -- and also the argument of this ticket itself.

    **The same two rows, the same numbers**: just mark the control arm as `arm='control'` and
    `control_sharpe` appears. So what is missing is not data, it is a field.
    """
    row = _headline(control_declared=True)

    assert float(row["control_sharpe"]) == 0.55
    assert bool(row["beats_control"]) is True


def test_the_headline_is_still_the_strategy_arm_positive_control() -> None:
    """Second positive control: the board mechanism itself is not broken -- the headline still
    takes the strategy arm and is not displaced by the control arm.

    Without this, the red above might only be "this family never made the board", and the probe
    would be measuring something else.
    """
    for declared in (True, False):
        # the board carries no exp_id; tell them apart by Sharpe: strategy arm 0.62 vs control 0.55
        assert float(_headline(declared)["sharpe"]) == 0.62


def test_a_control_arm_can_outscore_the_strategy_positive_control() -> None:
    """Third positive control: pin the **purpose** of this column -- it must be able to report
    bad news.

    When the control arm overtakes, `beats_control` must be False. A column that can only report
    True carries no information, and "the bare leg beat its own overlay" is exactly why the two
    macro_vol_target families were REJECTed.
    """
    rows = _rows(control_declared=True)
    rows.loc[rows["exp_id"] == "probe_sa5e_base_ma200", "sharpe"] = 0.90

    board = scoreboard(rows)
    row = board[board["family"] == _FAMILY].iloc[0]

    assert bool(row["beats_control"]) is False
