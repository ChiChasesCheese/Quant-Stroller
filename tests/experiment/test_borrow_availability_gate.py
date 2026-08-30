"""qs-e0dc: a short leg you cannot borrow is not a short leg.

``MarketStructure`` already answers "may this market be shorted" (``allow_short``) and even
names the mechanism (``short_requires_borrow`` — "going short here means borrowing the
underlying from somebody"). Nothing checked whether the borrow was actually available, so a
book could declare shortable=True and be scored on a leg that could never have been filled.

The measurement that motivated this (2026-08, an outside A-share long/short model audited
against jqdata's PIT margin list): **52.5% of its short holdings were not on the exchange's
shortable list in the month it held them** — 27% coverage in 2018, 65% by 2025. Correcting
for it alone took the strategy from Sharpe 2.04 to 1.12. Worse, routing selection through the
shortable pool instead made it *worse* (0.47 -> 0.20), because in A-shares the names with
downside alpha and the names you can borrow are close to disjoint.

So the gate reports coverage rather than a yes/no: "your short leg is 47% executable" is the
number a reader needs, and a single boolean would have hidden exactly the thing that mattered.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.data.quality import Severity
from quant.experiment.gates import borrow_availability_gate

IDX = pd.date_range("2020-01-01", periods=6, freq="D", tz="UTC")
CODES = ["A", "B", "C"]


def _weights(rows: list[list[float]]) -> pd.DataFrame:
    return pd.DataFrame(rows, index=IDX, columns=CODES, dtype=float)


def _shortable(rows: list[list[bool]]) -> pd.DataFrame:
    return pd.DataFrame(rows, index=IDX, columns=CODES, dtype=bool)


def test_long_only_book_is_not_subject_to_borrow() -> None:
    """No short exposure means nothing to locate — the gate must not fire on a long book,
    or every long-only CN run would start failing for a reason that cannot apply to it."""
    w = _weights([[0.5, 0.5, 0.0]] * 6)
    s = _shortable([[False, False, False]] * 6)
    gate = borrow_availability_gate(w, s)
    assert gate.severity is Severity.OK
    assert gate.detail["short_gross"] == 0.0


def test_fully_borrowable_short_leg_passes() -> None:
    w = _weights([[0.5, -0.5, 0.0]] * 6)
    s = _shortable([[True, True, True]] * 6)
    gate = borrow_availability_gate(w, s)
    assert gate.severity is Severity.OK
    assert gate.detail["covered_share"] == pytest.approx(1.0)


def test_unborrowable_short_leg_fails_and_reports_the_share() -> None:
    """The headline number is the coverage, not the verdict: a reviewer needs to see how much
    of the leg was fillable, because that is what scales the reported Sharpe."""
    w = _weights([[0.5, -0.25, -0.25]] * 6)
    s = _shortable([[True, True, False]] * 6)  # only half the short gross is locatable
    gate = borrow_availability_gate(w, s)
    assert gate.severity is Severity.FAIL
    assert gate.detail["covered_share"] == pytest.approx(0.5)
    assert "50" in gate.message  # the share is in the message, not buried in detail


def test_coverage_is_weighted_by_size_not_by_name_count() -> None:
    """One big unborrowable position and many tiny borrowable ones is NOT 90% covered.
    Counting names would let a book hide its real exposure behind a long tail of small,
    conveniently-locatable positions."""
    w = _weights([[0.0, -0.9, -0.1]] * 6)
    s = _shortable([[True, False, True]] * 6)
    gate = borrow_availability_gate(w, s)
    assert gate.detail["covered_share"] == pytest.approx(0.1)
    assert gate.severity is Severity.FAIL


def test_availability_is_point_in_time_not_a_terminal_snapshot() -> None:
    """A name that becomes shortable later must not retroactively legitimise earlier shorts —
    that is the same class of error as a terminal-survivor universe. Here B is only on the
    list from the 4th bar onward, so half the holding period is uncovered."""
    w = _weights([[0.0, -1.0, 0.0]] * 6)
    s = _shortable([[False, False, False]] * 3 + [[False, True, False]] * 3)
    gate = borrow_availability_gate(w, s)
    assert gate.detail["covered_share"] == pytest.approx(0.5)


def test_missing_availability_data_fails_closed() -> None:
    """An unknown locate is not a granted locate. A code absent from the availability panel
    (or NaN) counts as unborrowable, so a partial data pull cannot silently pass a book."""
    w = _weights([[0.0, -0.5, -0.5]] * 6)
    s = pd.DataFrame([[True]] * 6, index=IDX, columns=["B"], dtype=object)  # C missing entirely
    gate = borrow_availability_gate(w, s)
    assert gate.detail["covered_share"] == pytest.approx(0.5)
    assert gate.severity is Severity.FAIL


def test_threshold_is_explicit_and_reported() -> None:
    w = _weights([[0.0, -0.8, -0.2]] * 6)
    s = _shortable([[True, True, False]] * 6)
    lenient = borrow_availability_gate(w, s, min_covered_share=0.75)
    strict = borrow_availability_gate(w, s, min_covered_share=0.95)
    assert lenient.severity is Severity.OK
    assert strict.severity is Severity.FAIL
    assert strict.detail["min_covered_share"] == 0.95


def test_per_year_breakdown_is_reported() -> None:
    """Aggregate coverage hides a regime change. The audited model averaged 47.5% but ran at
    27% in 2018 and 65% in 2025 — a single mean would have made it look uniformly marginal
    rather than structurally impossible early on."""
    idx = pd.to_datetime(["2018-06-01", "2018-07-01", "2025-06-01", "2025-07-01"], utc=True)
    w = pd.DataFrame([[-1.0]] * 4, index=idx, columns=["A"], dtype=float)
    s = pd.DataFrame([[False], [False], [True], [True]], index=idx, columns=["A"], dtype=bool)
    gate = borrow_availability_gate(w, s)
    by_year = gate.detail["covered_share_by_year"]
    assert by_year["2018"] == pytest.approx(0.0)
    assert by_year["2025"] == pytest.approx(1.0)


def test_zero_weight_rows_do_not_dilute_coverage() -> None:
    """Bars with no short exposure carry no information about borrow and must be excluded
    from the denominator rather than counted as covered."""
    w = _weights([[0.0, -1.0, 0.0], [0.0, 0.0, 0.0]] * 3)
    s = _shortable([[False, True, False]] * 6)
    gate = borrow_availability_gate(w, s)
    assert gate.detail["covered_share"] == pytest.approx(1.0)
    assert np.isfinite(gate.detail["short_gross"])
