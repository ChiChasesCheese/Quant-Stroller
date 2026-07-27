"""qs-qqk — the scoring window is not the panel window.

``purged_embargo_split`` tiles its test folds over the BACK HALF of the series by design
(``test_starts = linspace(n // 2, n, ...)``). So a US panel spanning 2004→2026 is scored only on
2015→2026: **2008 was never out-of-sample**. Every stress table printed ``gfc_2008 = n/a``, and
``n/a`` was indistinguishable from "that window isn't in the data at all" — so the first version
of the PR #399 report read the panel's span as the scoring span and claimed GFC coverage it
never had.

Two boundaries are pinned here:

1. a panel starting in 2004 whose declared target event is the 2008 GFC must **FAIL loudly** —
   never a silent ``n/a``;
2. the same declaration with the event inside the scored half must pass.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.backtest.regime import DEFAULT_REGIMES, regime_breakdown
from quant.core.audit import Severity
from quant.core.research import purged_embargo_split
from quant.experiment.gates import scoring_coverage_gate


def _daily(start: str, end: str, *, seed: int = 0) -> pd.Series:
    idx = pd.date_range(start, end, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.Series(rng.normal(0.0004, 0.01, len(idx)), index=idx)


def _oos_index(data: pd.Series, *, n_folds: int = 5, embargo: int = 21) -> pd.DatetimeIndex:
    """The dates ``purged_embargo_split`` actually scores — the real OOS window."""
    idx = data.index
    assert isinstance(idx, pd.DatetimeIndex)
    folds = purged_embargo_split(idx, n_folds=n_folds, embargo=embargo)
    return pd.DatetimeIndex(np.concatenate([f[1].to_numpy() for f in folds])).sort_values()


# ------------------------------------------------------------------ the premise this guards
def test_premise_a_2004_panel_never_scores_2008() -> None:
    """Not a tautology — this asserts the split's documented back-half design, which is the
    whole reason the guard has to exist. If this ever fails, the guard's premise changed."""
    data = _daily("2004-01-01", "2026-06-30")
    oos = _oos_index(data)
    assert oos[0].year >= 2015, "test folds tile the back half — 2008 is in the training half"
    gfc_start, gfc_end = DEFAULT_REGIMES["gfc_2008"]
    assert not ((oos >= gfc_start) & (oos <= gfc_end)).any()
    assert data.index[0].year == 2004, "...even though the panel does contain 2008"


# ------------------------------------------------------------------ boundary 1: FAIL, not n/a
def test_target_event_in_the_training_half_fails_the_gate() -> None:
    data = _daily("2004-01-01", "2026-06-30")
    oos = _oos_index(data)

    gate = scoring_coverage_gate(oos, target_events=["gfc_2008"], data_index=data.index)

    assert gate.severity is Severity.FAIL
    assert "gfc_2008" in gate.message
    assert gate.detail["not_scored"] == {"gfc_2008": "train half"}
    # the coverage interval itself is on the record, so a report can never again read the
    # panel's span as the scoring span
    assert gate.detail["oos_start"] == str(oos[0].date())
    assert gate.detail["oos_end"] == str(oos[-1].date())
    assert gate.detail["oos_start"] > "2014-12-31"


def test_target_event_outside_the_panel_is_reported_as_such_not_as_train_half() -> None:
    """'the panel doesn't reach back that far' and 'the panel reaches back but never scored it'
    are different problems with different fixes — the whole complaint about bare n/a."""
    data = _daily("2016-01-01", "2026-06-30")
    oos = _oos_index(data)

    gate = scoring_coverage_gate(oos, target_events=["gfc_2008"], data_index=data.index)

    assert gate.severity is Severity.FAIL
    assert gate.detail["not_scored"] == {"gfc_2008": "outside panel"}


# ------------------------------------------------------------------ boundary 2: it can pass
def test_target_event_inside_the_scored_half_passes() -> None:
    data = _daily("2004-01-01", "2026-06-30")
    oos = _oos_index(data)

    gate = scoring_coverage_gate(oos, target_events=["hike_2022"], data_index=data.index)

    assert gate.severity is Severity.OK
    assert gate.detail["not_scored"] == {}
    assert gate.detail["scored"]["hike_2022"] > 200  # ~a full year of business days


def test_shifting_the_panel_start_moves_the_event_into_the_scored_half() -> None:
    """The prescribed fix ('otherwise re-slice the panel') must actually work: keep the target
    event, start the panel later so 2008 lands in the back half."""
    late = _daily("2001-01-01", "2010-12-31")
    oos = _oos_index(late)

    gate = scoring_coverage_gate(oos, target_events=["gfc_2008"], data_index=late.index)

    assert gate.severity is Severity.OK
    assert gate.detail["scored"]["gfc_2008"] > 0


def test_declaring_no_target_event_is_a_no_op_ok() -> None:
    data = _daily("2004-01-01", "2026-06-30")
    gate = scoring_coverage_gate(_oos_index(data), target_events=[], data_index=data.index)
    assert gate.severity is Severity.OK
    assert "no target event" in gate.message.lower()


def test_an_unknown_event_name_raises_rather_than_silently_passing() -> None:
    data = _daily("2004-01-01", "2026-06-30")
    with pytest.raises(ValueError, match="dotcom_2000"):
        scoring_coverage_gate(
            _oos_index(data), target_events=["dotcom_2000"], data_index=data.index
        )


def test_an_explicit_window_needs_no_registry_entry() -> None:
    """逃顶 research targets specific tops, not only the three canonical crises."""
    data = _daily("2004-01-01", "2026-06-30")
    oos = _oos_index(data)

    gate = scoring_coverage_gate(
        oos, target_events={"nasdaq_top_2021": ("2021-11-01", "2022-01-31")}, data_index=data.index
    )
    assert gate.severity is Severity.OK

    missed = scoring_coverage_gate(
        oos, target_events={"gfc_top_2007": ("2007-10-01", "2007-12-31")}, data_index=data.index
    )
    assert missed.severity is Severity.FAIL


# ------------------------------------------------------------------ AC2: the stress table itself
def test_stress_table_says_not_graded_train_half_instead_of_bare_nan() -> None:
    data = _daily("2004-01-01", "2026-06-30")
    oos = _oos_index(data)
    scored = data.reindex(oos)

    table = regime_breakdown(scored, data_index=data.index)

    assert table.loc["gfc_2008", "status"] == "not graded (train half)"
    assert table.loc["hike_2022", "status"] == "graded"
    assert table.loc["covid_2020", "status"] == "graded"
    assert np.isnan(table.loc["gfc_2008", "sharpe"]), "the metric is still honestly absent"


def test_stress_table_distinguishes_no_data_from_train_half() -> None:
    data = _daily("2016-01-01", "2026-06-30")
    scored = data.reindex(_oos_index(data))
    table = regime_breakdown(scored, data_index=data.index)
    assert table.loc["gfc_2008", "status"] == "no data"


def test_stress_table_without_a_data_index_admits_it_cannot_tell() -> None:
    """Legacy callers keep working, but a bare n/a must never again read as 'no overlap'."""
    data = _daily("2004-01-01", "2026-06-30")
    table = regime_breakdown(data.reindex(_oos_index(data)))
    assert table.loc["gfc_2008", "status"] == "not graded (coverage unknown)"
    assert table.loc["hike_2022", "status"] == "graded"
