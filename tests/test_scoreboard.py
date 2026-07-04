from __future__ import annotations

import pandas as pd

from quant.experiment.ledger import scoreboard


def _row(exp: str, fam: str, verdict: str, sharpe: float, dsr: str = "ok", n: int = 1) -> dict:
    return {
        "exp_id": exp,
        "family": fam,
        "verdict": verdict,
        "sharpe": sharpe,
        "n_trials": n,
        "gate_data_quality": "ok",
        "gate_truncation_invariance": "ok",
        "gate_deflated_sharpe": dsr,
        "gate_crowding": "ok",
    }


def test_scoreboard_keeps_best_per_family_sorted_desc() -> None:
    led = pd.DataFrame(
        [
            _row("a1", "fx_value", "PASS", 0.61),
            _row("a2", "fx_value", "REJECT", 0.30, dsr="fail"),  # weaker run of same family
            _row("b1", "fx_carry", "REJECT", 0.28, dsr="fail"),
        ]
    )
    sb = scoreboard(led)
    assert list(sb["family"]) == ["fx_value", "fx_carry"]  # sorted by best sharpe desc
    assert sb.iloc[0]["sharpe"] == 0.61  # best run of fx_value, not the 0.30 one
    assert dict(zip(sb["family"], sb["n_runs"], strict=False))["fx_value"] == 2  # counts all runs


def test_scoreboard_blocked_by_names_the_failing_gate() -> None:
    led = pd.DataFrame(
        [
            _row("a1", "fx_value", "PASS", 0.61),
            _row("b1", "dc_fx", "REJECT", -1.2, dsr="fail"),
        ]
    )
    sb = scoreboard(led).set_index("family")
    assert sb.loc["fx_value", "blocked_by"] == "-"  # a PASS is blocked by nothing
    assert sb.loc["dc_fx", "blocked_by"] == "deflated_sharpe"  # names the gate that killed it


def test_scoreboard_summary_counts_pass_rate() -> None:
    led = pd.DataFrame(
        [
            _row("a1", "fx_value", "PASS", 0.61),
            _row("b1", "fx_carry", "REJECT", 0.28, dsr="fail"),
            _row("c1", "dc_fx", "REJECT", -1.2, dsr="fail"),
        ]
    )
    sb = scoreboard(led)
    passed = (sb["verdict"] == "PASS").sum()
    assert passed == 1 and len(sb) == 3  # 1 of 3 families cleared — the multiple-testing reality


def test_scoreboard_reports_cum_trials_and_dsr_prob() -> None:
    # 累计 N + 当前 DSR: cum_trials is the family's cumulative trial charge (max of row count
    # and the largest recorded n_trials — same rule the harness charges by), and dsr_prob is
    # the recorded DSR probability of the family's best run.
    led = pd.DataFrame(
        [
            {**_row("a1", "fx_value", "REJECT", 0.30, dsr="fail", n=1), "dsr_prob": 0.61},
            {**_row("a2", "fx_value", "PASS", 0.61, n=2), "dsr_prob": 0.97},
            {**_row("b1", "mom", "REJECT", 0.28, dsr="fail", n=150), "dsr_prob": 0.40},
        ]
    )
    sb = scoreboard(led).set_index("family")
    assert sb.loc["fx_value", "cum_trials"] == 2  # 2 rows, max recorded charge 2
    assert sb.loc["mom", "cum_trials"] == 150  # a sweep charged 150 up front, 1 row
    assert sb.loc["fx_value", "dsr_prob"] == 0.97  # the BEST run's probability
    assert sb.loc["mom", "dsr_prob"] == 0.40


def test_scoreboard_tolerates_legacy_rows_without_dsr_prob() -> None:
    # rows recorded before dsr_prob existed load as NaN via union_by_name — the scoreboard
    # must still render them (NaN dsr_prob), not crash.
    led = pd.DataFrame([_row("a1", "fx_value", "PASS", 0.61)])  # no dsr_prob column at all
    sb = scoreboard(led)
    assert "cum_trials" in sb.columns and "dsr_prob" in sb.columns
    assert pd.isna(sb.loc[0, "dsr_prob"])
    assert sb.loc[0, "cum_trials"] == 1
