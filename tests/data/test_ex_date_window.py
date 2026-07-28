"""ex_date_free_window — the §2.3 window-selection guard (qs-spuj).

Design: docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md §2.3. Stock
cadence-invariance comparisons cannot honestly span an ex-date (the vendor adjustment table has
no intraday resolution), so the exemption must be decided EXPLICITLY at window-selection time —
this file pins the positive case (a window containing a known split/dividend is flagged
ineligible, with the offending dates named) and the negative case (a window with no known
corporate action passes clean), so a later CI-matrix consumer (qs-uou4) can rely on the contract
instead of re-deriving it.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from quant.data.raw import ExDateWindowCheck, ex_date_free_window, raw_ex_dates


@pytest.fixture()
def events(tmp_path: Path) -> Path:
    base = tmp_path / "raw" / "eodhd"
    (base / "div" / "US").mkdir(parents=True)
    (base / "splits" / "US").mkdir(parents=True)
    (base / "splits" / "US" / "SPLITCO.json").write_text(
        json.dumps([{"date": "2024-03-15", "split": "2.000000/1.000000"}])
    )
    (base / "div" / "US" / "DIVCO.json").write_text(
        json.dumps(
            [{"date": "2024-05-10", "value": 0.5, "unadjustedValue": 0.5, "currency": "USD"}]
        )
    )
    return tmp_path


def test_raw_ex_dates_unions_splits_and_dividends(events: Path) -> None:
    dates = raw_ex_dates("SPLITCO", root=events)
    assert [d.date().isoformat() for d in dates] == ["2024-03-15"]
    dates = raw_ex_dates("DIVCO", root=events)
    assert [d.date().isoformat() for d in dates] == ["2024-05-10"]


def test_raw_ex_dates_empty_for_a_code_with_no_known_actions(events: Path) -> None:
    assert raw_ex_dates("QUIET", root=events).empty


# --------------------------------------------------------------------------- window eligibility


def test_window_containing_a_known_ex_date_is_ineligible(events: Path) -> None:
    """Positive case: a window spanning the split date must be flagged, with the exact date
    named — not silently skipped, not a bare boolean with no evidence."""
    result = ex_date_free_window(["SPLITCO"], "2024-03-01", "2024-03-31", root=events)
    check = result["SPLITCO"]
    assert isinstance(check, ExDateWindowCheck)
    assert check.eligible is False
    assert [d.date().isoformat() for d in check.ex_dates] == ["2024-03-15"]


def test_window_not_containing_any_known_ex_date_is_eligible(events: Path) -> None:
    """Negative case: a window that dodges every known ex-date passes clean — this is the
    branch a cadence-invariance comparison is actually allowed to run unqualified on."""
    result = ex_date_free_window(["SPLITCO"], "2024-01-01", "2024-02-28", root=events)
    check = result["SPLITCO"]
    assert check.eligible is True
    assert check.ex_dates == ()


def test_window_boundary_dates_are_inclusive(events: Path) -> None:
    """A window ending exactly ON the ex-date must still catch it — an off-by-one here would
    silently let the honest-boundary case (§2.3's whole point) slip through uncaught."""
    result = ex_date_free_window(["SPLITCO"], "2024-03-15", "2024-03-15", root=events)
    assert result["SPLITCO"].eligible is False


def test_multiple_codes_evaluated_independently(events: Path) -> None:
    result = ex_date_free_window(
        ["SPLITCO", "DIVCO", "QUIET"], "2024-01-01", "2024-12-31", root=events
    )
    assert result["SPLITCO"].eligible is False
    assert result["DIVCO"].eligible is False
    assert result["QUIET"].eligible is True


def test_a_code_with_no_archived_events_is_always_eligible(events: Path) -> None:
    """A code the vendor never recorded any corporate action for (no splits/div json at all)
    is eligible by construction — nothing to exempt against, per raw_ex_dates' documented
    empty-frame contract for a missing archive."""
    result = ex_date_free_window(["GHOST"], "2000-01-01", "2030-01-01", root=events)
    assert result["GHOST"].eligible is True
