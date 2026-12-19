"""A row records for itself "my ratio is computed on self-financing, and nobody has said what I
actually am", and the scoreboard still treats it as an unqualified result (the sister hole of
qs-e1nu.35: the financing side).

``Tearsheet.financing_undisclosed`` and ``beta_dominated`` are two fields of the same shape: the
gate saw it and the row recorded it, but the reason table of ``unreviewable_passes`` does not
contain it, so the conclusion never reaches the scoreboard. ``gate_financing_disclosure`` is also
warn-only (like ``gate_report_beta_dominated``, and likewise rightly so -- a truly self-financing
book is legitimate).

Measured on the main ledger (478 rows): 139 rows recorded ``ts_financing_undisclosed``, and of the
14 PASSes 1 row is True -- ``multiasset_tsmom/deep_macro_trend_mop2012`` (sharpe 0.606, residual
alpha +0.638, ``financing_source=None``). After qs-e1nu.34/.35 are fixed, **it is the only
unqualified PASS on the whole board**. And it is a multi-asset trend-following book: by
construction levered futures / long-short, so financing cost is no rounding error.

The probe uses a synthetic ledger: the claim is about the **projection mechanism**.
"""

from __future__ import annotations

import pandas as pd

from quant.experiment.ledger import MIN_DEPLOYABLE_SHARPE, unreviewable_passes

_UNDISCLOSED = "probe_fin_undisclosed"  # self-recorded financing_undisclosed=True
_DISCLOSED = "probe_fin_disclosed"  # same shape, but the financing source is declared


def _rows() -> pd.DataFrame:
    """Both rows are PASS, both have a span, both are above the floor, both are alpha stacks,
    neither is beta-dominated.

    This deliberately makes **none** of the four existing reasons of
    :func:`unreviewable_passes` hold, so that if it still does not flag the row, the only
    explanation is that it does not look at the financing declaration -- not that the fixture
    happened to sidestep it.
    """
    base = {
        "verdict": "PASS",
        "stack": "alpha",
        "arm": "strategy",
        "ts_n_obs": 13412,
        "sharpe": 0.606,
        "ts_beta": -0.030,
        "ts_alpha_sharpe": 0.638,
        "ts_beta_dominated": False,
        "n_trials": 1,
    }
    return pd.DataFrame(
        [
            {
                **base,
                "exp_id": "probe_fin_a",
                "family": _UNDISCLOSED,
                "ts_financing_undisclosed": True,
                "financing_source": None,
            },
            {
                **base,
                "exp_id": "probe_fin_b",
                "family": _DISCLOSED,
                "ts_financing_undisclosed": False,
                "financing_source": "ibkr_margin",
            },
        ]
    )


def _flagged(ledger: pd.DataFrame) -> set[str]:
    return set(unreviewable_passes(ledger)["family"].astype(str))


def test_a_financing_undisclosed_pass_cannot_be_presented_as_an_unqualified_result() -> None:
    """Core contract: once a row records for itself "my ratio is computed on self-financing, and
    nobody has said what I actually am", it can no longer appear as an unqualified result."""
    assert _UNDISCLOSED in _flagged(_rows())


def test_a_disclosed_pass_is_never_flagged_positive_control() -> None:
    """Positive control one: the criterion must **be able to answer correctly** -- the row that
    declared its financing source is not flagged today, and must not be flagged after the fix."""
    assert _DISCLOSED not in _flagged(_rows())


def test_the_row_evades_all_four_existing_reasons_positive_control() -> None:
    """Positive control two: pin "why it escapes today", so nobody later takes it for a fixture
    coincidence."""
    row = _rows().set_index("family").loc[_UNDISCLOSED]

    assert str(row["stack"]) == "alpha"  # the no-benchmark reason is waived for alpha
    assert pd.notna(row["ts_n_obs"])  # no-span reason does not apply
    assert float(row["sharpe"]) > MIN_DEPLOYABLE_SHARPE  # below-floor reason does not apply
    assert not bool(row["ts_beta_dominated"])  # beta-dominated reason does not apply
    assert bool(row["ts_financing_undisclosed"])  # and it indeed did not declare financing


def test_the_detector_can_fire_at_all_positive_control() -> None:
    """Positive control three: ``unreviewable_passes`` really **can reach** this fixture -- wipe
    the span and it is flagged immediately. Without this, the red above might only mean "the
    DataFrame I built never even entered the function"."""
    rows = _rows()
    rows.loc[rows["family"] == _UNDISCLOSED, "ts_n_obs"] = pd.NA

    assert _UNDISCLOSED in _flagged(rows)
