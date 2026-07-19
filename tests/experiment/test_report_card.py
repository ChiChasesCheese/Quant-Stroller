"""ReportCard projection — ledger row → DecayReport-aligned desk fields."""

from __future__ import annotations

from quant.experiment.report_card import report_card_from_row


def test_pass_row_maps_to_continue_track() -> None:
    card = report_card_from_row(
        {
            "family": "mom_12_1",
            "verdict": "PASS",
            "blocked_by": "-",
            "cum_trials": 12,
            "meta": {"mechanism": "12-1 momentum"},
        }
    )
    assert card.family == "mom_12_1"
    assert card.mechanism == "12-1 momentum"
    assert card.n_trials == 12
    assert card.blocked_by == ()
    assert card.next_action == "OK — continue track"
    assert "edge claim holds" in card.who_loses


def test_fail_row_surfaces_blocked_by() -> None:
    card = report_card_from_row(
        {
            "family": "noise",
            "verdict": "FAIL",
            "blocked_by": "deflated_sharpe",
            "n_trials": 40,
        }
    )
    assert card.blocked_by == ("deflated_sharpe",)
    assert "deflated_sharpe" in card.who_loses
    assert "archive REJECT" in card.next_action
    assert card.mechanism == "(unspecified)"


def test_explicit_decay_fields_win() -> None:
    card = report_card_from_row(
        {
            "family": "book_a",
            "verdict": "PASS",
            "who_loses": "live Sharpe eroded",
            "next_action": "archive REJECT — edge decayed",
            "blocked_by": ("live_decay",),
            "n_runs": 3,
        }
    )
    assert card.who_loses == "live Sharpe eroded"
    assert card.next_action == "archive REJECT — edge decayed"
    assert card.blocked_by == ("live_decay",)
    assert card.n_trials == 3
