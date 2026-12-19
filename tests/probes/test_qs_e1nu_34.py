"""The same book recorded several times at different charges; the scoreboard presents the
cheapest one (qs-e1nu.34).

PR #662 (qs-e1nu.23) masked the rows posing under "no arm declared". This is a second hole of the
same shape, and one that **cannot be dodged whether or not arm is declared**: DSR's billing
boundary is ``family``, and ``family=`` is a free string at the call site. Rename the family of
an arm and ``family_history`` resets to zero and bills afresh; the same book can then sit on the
books as both PASS and REJECT, while ``scoreboard`` presents only the lightest-charged branch.

In the main ledger (478 rows) this has happened twice, and both times it reached the PASS board
on origin/main:

* Sharpe ``0.609106`` has four rows, the same book -- ``fx_value_full_nt2`` (n_trials=2,
  **PASS**), ``fx_value_full_nt3`` (3, REJECT), ``sleeve_fx_value`` (4, REJECT),
  ``fx_value_sweep_3`` (9, REJECT). The ``nt2``/``nt3`` in the exp_id are n_trials itself:
  someone ran a sensitivity analysis on the gate, both branches were written to the ledger, and
  the scoreboard took the branch that passed the gate as the family's result.
* Sharpe ``2.6454556481331659`` (identical in all 17 significant digits) has two rows --
  ``podM_synthetic_ewbench`` (family ``cn_ew_bench``, cumulative charge 1, **PASS**) and
  ``podM_synthetic_dose_top2pct`` (family ``cn_billboard_screen``, cumulative charge 48,
  REJECT). ``ts_n_obs`` / ``ts_beta`` /
  ``ts_alpha_sharpe`` / ``ts_cagr`` / ``ts_max_drawdown`` / ``lookback`` / ``holding`` /
  ``market`` / ``stack`` / ``arm`` are all identical field by field; the only difference is the
  family name. This is a controlled experiment the ledger ran on itself by accident: change one
  variable, and the verdict flips.

Why this is a defect and not a matter of taste: the contract of ``family_history`` explicitly
says "never relax" (never-lenient, see :func:`quant.experiment.ledger._cumulative_trials` and
ADR-0009). When the books hold both a high-charge REJECT and a low-charge PASS of the same
book, **the honest branch is the high-charge one**; reporting the low-charge branch as the
family's result is exactly the one direction this module must never go.

What gets fixed is the projection, not the log (ADR-0004 change the projection, not the log):
both rows stay in the append-only log, and ``scoreboard`` must not present only the cheap one.

The probe uses a synthetic ledger -- the claim is about the **scoreboard mechanism**, not about
the six specific rows in the main ledger (``tests/conftest.py`` also points ``$QUANT_LEDGER`` at
a tmp path, so tests cannot read the developer's main ledger).
"""

from __future__ import annotations

import pandas as pd

from quant.experiment.ledger import scoreboard

#: The key that identifies "the same book" must be **numeric identity** and not the name: these
#: two rows have bit-identical Sharpe and the same sample length. Taken from the real pair in the
#: main ledger (podM_synthetic_ewbench / podM_synthetic_dose_top2pct).
_SHARPE = 2.6454556481331659
_N_OBS = 450

_CHEAP_FAMILY = "probe_e1nu34_cheap"  # new family, history reset -> charge 1 -> PASS
_HONEST_FAMILY = "probe_e1nu34_honest"  # old family, sibling arms already took it to 48 -> REJECT
_UNRELATED_FAMILY = "probe_e1nu34_unrelated"  # a truly independent book


def _rows(*, duplicated: bool) -> pd.DataFrame:
    """One book recorded twice at different charges with opposite verdicts; plus an unrelated
    genuine PASS as a control.

    With ``duplicated=False`` the cheap row's numbers are nudged apart, so it is **no longer the
    same book** -- this proves the probe measures "duplication", not "every PASS is suspect".
    """
    cheap_sharpe = _SHARPE if duplicated else _SHARPE - 0.5
    cheap_obs = _N_OBS if duplicated else _N_OBS + 700
    return pd.DataFrame(
        [
            {
                "exp_id": "probe_e1nu34_ewbench",
                "family": _CHEAP_FAMILY,
                "verdict": "PASS",
                "sharpe": cheap_sharpe,
                "stack": "alpha",
                "arm": "strategy",
                "ts_n_obs": cheap_obs,
                "n_trials": 1,
                "n_trials_effective": 1,
            },
            {
                "exp_id": "probe_e1nu34_dose_top2pct",
                "family": _HONEST_FAMILY,
                "verdict": "REJECT",
                "sharpe": _SHARPE,
                "stack": "alpha",
                "arm": "strategy",
                "ts_n_obs": _N_OBS,
                "n_trials": 12,
                "n_trials_effective": 48,
            },
            {
                "exp_id": "probe_e1nu34_genuine",
                "family": _UNRELATED_FAMILY,
                "verdict": "PASS",
                "sharpe": 0.606,
                "stack": "alpha",
                "arm": "strategy",
                "ts_n_obs": 13412,
                "n_trials": 1,
                "n_trials_effective": 3,
            },
        ]
    )


def _verdict_of(board: pd.DataFrame, family: str) -> str:
    return str(board.loc[board["family"] == family, "verdict"].iloc[0])


def test_a_book_rejected_at_a_higher_charge_is_not_reported_as_a_pass_elsewhere() -> None:
    """Core contract: the **most honest** charge the same book carries on the books decides how
    it is presented, not the cheapest one.

    The two rows record the same book (bit-identical Sharpe, same sample length); one charged 1
    and reports PASS, the other charged 48 and reports REJECT. The never-lenient contract of
    ``family_history`` says the high-charge branch is the honest one, so the cheap branch must not
    appear on the board as a PASS.
    """
    board = scoreboard(_rows(duplicated=True))

    assert _verdict_of(board, _CHEAP_FAMILY) != "PASS"


def test_the_two_rows_really_are_one_book_positive_control() -> None:
    """Positive control one: pin the fixture itself -- this really is the same book, not two that
    look alike.

    Without this, the red above might only mean "I built it wrong". Bit-equality + equal sample
    length is how the real pair in the main ledger is identified.
    """
    rows = _rows(duplicated=True)
    cheap = rows[rows["family"] == _CHEAP_FAMILY].iloc[0]
    honest = rows[rows["family"] == _HONEST_FAMILY].iloc[0]

    assert repr(float(cheap["sharpe"])) == repr(float(honest["sharpe"]))
    assert int(cheap["ts_n_obs"]) == int(honest["ts_n_obs"])
    assert int(cheap["n_trials_effective"]) < int(honest["n_trials_effective"])


def test_scoreboard_does_report_pass_for_a_book_with_no_cheaper_twin_positive_control() -> None:
    """Positive control two: this criterion must be **able to answer correctly** -- a genuine PASS
    with no duplicate must still report PASS.

    A detector that rules out every PASS is the same as no detector (the "detector that never had
    the power to answer correctly" of qs-ge8a in the README).
    """
    board = scoreboard(_rows(duplicated=True))

    assert _verdict_of(board, _UNRELATED_FAMILY) == "PASS"


def test_a_merely_similar_book_is_not_a_duplicate_positive_control() -> None:
    """Positive control three: the criterion must watch for "the same book", not "roughly alike".

    Nudge the cheap row's Sharpe and sample length apart and it is an independent book, and
    reporting PASS is right -- this is green today and must **stay** green after the fix,
    otherwise the fix has been drawn too wide.
    """
    board = scoreboard(_rows(duplicated=False))

    assert _verdict_of(board, _CHEAP_FAMILY) == "PASS"
