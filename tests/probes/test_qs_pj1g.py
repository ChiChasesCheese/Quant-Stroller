"""A ledger row that can move the DSR dispersion yet pays no cumulative trial charge (qs-pj1g).

`gate_book` is the **second verdict producer** outside `run_experiment`, and it directly
contradicts ADR-0004. It computes its own verdict (running only the DSR + dispersion gates) and
`record()`s it to the ledger; what it writes is `verdict` / `sharpe` / `gate_*`, **without**
`n_trials_effective*`, and it never calls `family_history` anywhere along the way.

So the same row is consumed **asymmetrically** downstream:

* `_realized_dispersion` reads its `sharpe` -- it **takes part** in deciding this family's DSR
  benchmark;
* `_cumulative_trials` cannot recognize it (neither `n_trials_effective` nor `n_trials`) -- it
  **contributes 0** to cumulative billing.

A row that pays no trial fee yet can move the benchmark can go both ways: it can use a pretty
sharpe to pull the dispersion down and the benchmark with it, or, like pod H, push the benchmark
to 39.30 with a single -118.22 row. The billing-integrity epic that just wrapped up
(`unpromoted_charges` / `pod_verdicts_without_ledger`) closed two other entrances; this is the
third.

The probe pins the **invariant** and not the implementation: *any row that can move the
dispersion must be charged*. That way, even if `gate_book` later takes a different path, as long
as it still writes to the ledger this still holds.

**Fixed (2026-08-02)**: `gate_book` calls `family_history` to pay **before** building the gates,
and writes the three columns `n_trials` / `n_trials_effective` / `n_trials_effective_scope` into
the row -- the same convention as `run_experiment`. ADR-0004 says verdicts should come from one
place; until we converge on that, the second producer at least has to settle the same account.
The xfail marker was removed with it, and the probe became a permanent regression guard.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.experiment.book import gate_book
from quant.experiment.ledger import family_history

_FAMILY = "probe_qs_pj1g_book"


def _pods() -> dict[str, pd.Series]:
    """Two low-correlation pod return series -- enough for allocate/gate to run through; the
    values themselves take no part in the assertions."""
    idx = pd.date_range("2020-01-01", periods=400, freq="B", tz="UTC")
    rng = np.random.default_rng(7)
    return {
        "a": pd.Series(rng.normal(0.0004, 0.01, len(idx)), index=idx),
        "b": pd.Series(rng.normal(0.0003, 0.012, len(idx)), index=idx),
    }


def _book_row(root: Path, *, n_trials: int = 5) -> None:
    gate_book(
        _pods(),
        n_trials=n_trials,
        window=60,
        family=_FAMILY,
        ledger_root=root,
        exp_id="probe_qs_pj1g",
    )


def test_a_book_verdict_pays_the_cumulative_charge(tmp_path: Path) -> None:
    """Core contract: if a search happened, it must be recorded on this family's account."""
    _book_row(tmp_path, n_trials=5)

    prior_trials, _ = family_history(tmp_path, _FAMILY)

    assert prior_trials >= 5


def test_that_same_row_does_move_the_dispersion_positive_control(tmp_path: Path) -> None:
    """Positive control -- and also the **crux** of this bug.

    The same row **really is** read by the dispersion side. If neither side could see it, it
    would just be an inert row of data, not worth a ticket; it is a live hazard precisely
    because one side bills it and the other lets it ride free. This also guarantees that the red
    above is caused by "not charged", not "the row was never written at all".

    There cannot be fewer than 3 rows: ``_realized_dispersion`` returns ``None`` before
    ``len(kept) >= 3``. This control originally wrote only two rows, so what it measured was that
    threshold and not the visibility of book rows -- the same kind of mistake that is exactly why
    qs-ge8a was withdrawn.

    After the fix this pins **both sides agreeing**: the same rows both determine the benchmark
    and pay their bill. Before the fix it pinned ``prior_trials == 0`` (that asymmetry itself);
    now that number is 15.
    """
    for i in range(3):
        gate_book(
            _pods(),
            n_trials=5,
            window=60,
            family=_FAMILY,
            ledger_root=tmp_path,
            exp_id=f"probe_qs_pj1g_{i}",
        )

    prior_trials, dispersion = family_history(tmp_path, _FAMILY)

    assert dispersion is not None  # three pure book rows -> the benchmark is decided by them
    assert prior_trials >= 15  # ...and now they really do pay (3 rows x 5 trials)


def test_the_counter_itself_works_positive_control(tmp_path: Path) -> None:
    """Second positive control: the billing counter itself is fine -- an ordinary row carrying
    n_trials is counted.

    Without this, the red above might be because `family_history` always returns 0 on an empty
    directory / a new family, in which case the probe would be measuring something else all
    along (the lesson of qs-ge8a).
    """
    from quant.experiment.ledger import record

    record(
        {"exp_id": "probe_plain", "family": _FAMILY, "verdict": "REJECT", "n_trials": 5},
        root=tmp_path,
    )

    prior_trials, _ = family_history(tmp_path, _FAMILY)

    assert prior_trials >= 5
