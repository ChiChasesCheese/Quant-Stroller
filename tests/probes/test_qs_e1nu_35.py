"""A row records for itself "my Sharpe is basically beta", and the scoreboard still ranks it above
real alpha by absolute Sharpe (qs-e1nu.35).

When ``quant.experiment.harness`` writes the flat ``ts_*`` columns, a comment states the reason
(harness.py:931-935):

    ...so the scoreboard can rank on ALPHA instead of an absolute Sharpe that may be mostly
    market beta.

**This intent was never implemented.** :func:`quant.experiment.ledger.scoreboard` reads only
``sharpe``, and never ``ts_alpha_sharpe`` / ``ts_beta_dominated``; and the three reasons of
:func:`unreviewable_passes` -- this repo's existing channel for "this row cannot be counted as a
win" -- (no benchmark / no span / below floor) happen not to cover beta domination at all.

Measured on the main ledger (478 rows, 14 PASSes, of which only 3 left a tearsheet):

===================================  ======  ========  ===============  ==========
row                                  sharpe  ts_beta   ts_alpha_sharpe  dominated
===================================  ======  ========  ===============  ==========
cn_ew_bench/podM_synthetic_ewbench    2.645     1.004           -3.883  True
risk_parity/risk_parity_sleeve        0.688     0.939           -1.428  True
multiasset_tsmom/deep_macro_trend     0.606    -0.030           +0.638  False
===================================  ======  ========  ===============  ==========

Two rows that are beta-dominated with **negative** residual alpha rank above the only row with
positive residual alpha. And both rows explicitly declared ``arm="strategy"`` -- the arm rule of
PR #662 by design cannot touch them, so this is not something #662 missed; it is **another
hole**.

The gate saw it and recorded it: ``gate_report_beta_dominated`` is ``warn`` for both rows. But it
WARNs by design
(``tearsheet.report_gate``:"Never itself a FAIL: a deliberate beta-tilt pod is legitimate"),
and that reason is **right** -- the dispute is not whether the gate should FAIL, but that the
scoreboard should not rank by absolute Sharpe: a deliberate beta-tilt pod is legitimate, but it
should not rank above real alpha, and still less appear as "what this direction turned up".

The probe uses a synthetic ledger: the claim is about the **projection mechanism**.
"""

from __future__ import annotations

import pandas as pd

from quant.experiment.ledger import MIN_DEPLOYABLE_SHARPE, scoreboard, unreviewable_passes

_BETA_BOOK = "probe_e1nu35_beta_book"  # EW-benchmark shape: beta~1, negative residual alpha
_REAL_ALPHA = "probe_e1nu35_real_alpha"  # low absolute Sharpe, but positive residual alpha


def _rows() -> pd.DataFrame:
    """Both rows are PASS, both have a span, both are above MIN_DEPLOYABLE_SHARPE, both are alpha
    stacks.

    This deliberately makes **none** of the three existing reasons of
    :func:`unreviewable_passes` hold, so that if it still does not flag the row, the only
    explanation is that it does not look at beta domination -- not that the fixture happened to
    sidestep it.
    """
    return pd.DataFrame(
        [
            {
                "exp_id": "probe_e1nu35_ewbench",
                "family": _BETA_BOOK,
                "verdict": "PASS",
                "sharpe": 2.645,
                "stack": "alpha",
                "arm": "strategy",
                "ts_n_obs": 450,
                "ts_sharpe": 2.645,
                "ts_beta": 1.004,
                "ts_alpha_sharpe": -3.883,
                "ts_beta_dominated": True,
                "n_trials": 1,
            },
            {
                "exp_id": "probe_e1nu35_trend",
                "family": _REAL_ALPHA,
                "verdict": "PASS",
                "sharpe": 0.606,
                "stack": "alpha",
                "arm": "strategy",
                "ts_n_obs": 13412,
                "ts_sharpe": 0.606,
                "ts_beta": -0.030,
                "ts_alpha_sharpe": 0.638,
                "ts_beta_dominated": False,
                "n_trials": 1,
            },
        ]
    )


def _flagged(ledger: pd.DataFrame) -> set[str]:
    return set(unreviewable_passes(ledger)["family"].astype(str))


def test_a_beta_dominated_pass_cannot_be_presented_as_an_unqualified_result() -> None:
    """Core contract: once a row records for itself "my Sharpe is mostly beta and my residual
    alpha is negative", it can no longer appear as an unqualified result.

    The docs of ``unreviewable_passes`` say it covers "PASS rows nobody can check", and its third
    reason (below floor) guards exactly "clearing delta does not mean the absolute level is worth
    trading". Beta domination is the other half of the same thing: the absolute level is high
    enough, but that height was not earned by this strategy.
    """
    assert _BETA_BOOK in _flagged(_rows())


def test_the_scoreboard_exposes_the_alpha_it_says_it_exists_to_rank_on() -> None:
    """The second claim, taking the literal meaning of the sentence at ``harness.py:931-935``.

    That comment says the flat ``ts_*`` columns are written "so the scoreboard can rank on ALPHA
    instead of an absolute Sharpe that may be mostly market beta". Then the scoreboard must have
    **at least one column** carrying that alpha -- today it has none: ``scoreboard()`` drops
    ``ts_alpha_sharpe`` entirely, and a reader of the board has no way to know that the top row's
    residual alpha is **-3.883**.

    This is more direct than the one above: that one asks "is it flagged", this one asks "is the
    number there". Fixing either one will XPASS, which is exactly the wrap-up pressure we want.
    """
    board = scoreboard(_rows())

    assert [c for c in board.columns if "alpha" in str(c).lower()]


def test_the_alpha_number_is_present_in_the_ledger_positive_control() -> None:
    """Positive control: its absence from the board is **not because the books lack it**.

    The data is right there in the row, and this row's absolute Sharpe is the highest in the
    table -- so ranking by ``sharpe`` necessarily puts it first. These three assertions **still
    hold** after the fix (what gets fixed is the projection, not this row's numbers).
    """
    rows = _rows()
    beta = rows.set_index("family").loc[_BETA_BOOK]

    assert float(beta["ts_alpha_sharpe"]) == -3.883
    assert float(beta["ts_beta"]) > 1.0
    assert float(beta["sharpe"]) == float(rows["sharpe"].max())


def test_the_detector_can_fire_at_all_positive_control() -> None:
    """Positive control one: ``unreviewable_passes`` really **can reach** this fixture -- wipe the
    beta row's span and it is flagged immediately.

    Without this, the red above might only mean "the DataFrame I built never even entered the
    function".
    """
    rows = _rows()
    rows.loc[rows["family"] == _BETA_BOOK, "ts_n_obs"] = pd.NA

    assert _BETA_BOOK in _flagged(rows)


def test_a_positive_alpha_pass_is_never_flagged_positive_control() -> None:
    """Positive control two: the criterion must **be able to answer correctly** -- the row with
    positive residual alpha and a sufficient sample is not flagged today, and must not be flagged
    after the fix either. A detector that flags every PASS is the same as no detector.
    """
    assert _REAL_ALPHA not in _flagged(_rows())


def test_the_beta_row_evades_all_three_existing_reasons_positive_control() -> None:
    """Positive control three: pin "why it escapes today", so nobody later takes it for a fixture
    coincidence.

    Each of the three existing reasons fails to hold: it is an alpha stack (the no-benchmark
    reason is waived for alpha), it has a span, and its absolute Sharpe is far above the floor --
    so the higher the absolute Sharpe, the safer it is, and that is exactly the anomaly this
    ticket fixes.
    """
    beta_row = _rows().set_index("family").loc[_BETA_BOOK]

    assert str(beta_row["stack"]) == "alpha"  # no-benchmark reason does not apply
    assert pd.notna(beta_row["ts_n_obs"])  # no-span reason does not apply
    assert float(beta_row["sharpe"]) > MIN_DEPLOYABLE_SHARPE  # below-floor reason does not apply
    assert float(beta_row["ts_alpha_sharpe"]) < 0.0  # and its residual alpha is in fact negative
