"""Confirmed → papertrack → incubation feed (qs-av1).

Hermetic: inject equity under a papertrack out_root (no LiveEngine / network).
``deployable`` still requires ``incubation.passed`` — no DryRunReady seal.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.experiment.decay_monitor import DefaultDecayMonitor
from quant.experiment.incubation import incubation_gate
from quant.experiment.ledger import scoreboard
from quant.experiment.report_card import report_card_from_row
from quant.papertrack.incubation_feed import (
    book_decay_inputs_from_papertrack,
    feed_incubation_from_papertrack,
    incubation_returns_for_confirmed,
    register_confirmed,
    write_paper_returns,
)


def _returns(start: str, days: int, daily_mean: float = 0.001, seed: int = 7) -> pd.Series:
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start, periods=days, freq="D", tz="UTC")
    return pd.Series(rng.normal(daily_mean, 0.002, days), index=idx, name="ret")


def test_register_then_feed_grows_days_elapsed(tmp_path: Path) -> None:
    name = "sleeve_a"
    decision = pd.Timestamp("2026-01-01", tz="UTC")
    register_confirmed(name, decision_ts=decision, out_root=tmp_path)

    write_paper_returns(name, _returns("2026-01-01", 30), out_root=tmp_path)
    short = feed_incubation_from_papertrack(name, since=decision, out_root=tmp_path)
    v_short = incubation_gate(short, min_days=90)
    assert v_short.passed is False
    assert v_short.days_elapsed < 90

    write_paper_returns(name, _returns("2026-01-01", 120), out_root=tmp_path)
    long = feed_incubation_from_papertrack(name, since=decision, out_root=tmp_path)
    v_long = incubation_gate(long, min_days=90, min_sharpe=0.0)
    assert v_long.days_elapsed > v_short.days_elapsed
    assert v_long.passed is True


def test_feed_slices_out_pre_decision_returns(tmp_path: Path) -> None:
    name = "sleeve_b"
    decision = pd.Timestamp("2026-02-01", tz="UTC")
    # Track starts before decision — incubation must ignore pre-decision days.
    write_paper_returns(name, _returns("2026-01-01", 90), out_root=tmp_path)
    fed = feed_incubation_from_papertrack(name, since=decision, out_root=tmp_path)
    assert fed.index.min() >= decision
    v = incubation_gate(fed, min_days=90)
    assert v.days_elapsed < 90


def test_incubation_returns_map_keyed_by_registered_name(tmp_path: Path) -> None:
    decision = pd.Timestamp("2026-01-01", tz="UTC")
    register_confirmed("alpha", decision_ts=decision, out_root=tmp_path)
    write_paper_returns("alpha", _returns("2026-01-01", 100), out_root=tmp_path)
    mapping = incubation_returns_for_confirmed(out_root=tmp_path)
    assert "alpha" in mapping
    assert len(mapping["alpha"]) > 0


def test_missing_track_returns_empty_series(tmp_path: Path) -> None:
    fed = feed_incubation_from_papertrack(
        "ghost", since=pd.Timestamp("2026-01-01", tz="UTC"), out_root=tmp_path
    )
    assert fed.empty
    assert incubation_gate(fed).passed is False


def test_report_card_surfaces_deployable() -> None:
    card = report_card_from_row(
        {
            "family": "sleeve_a",
            "verdict": "PASS",
            "confirmed": True,
            "deployable": True,
            "cum_trials": 3,
            "meta": {"mechanism": "xs momentum"},
        }
    )
    assert card.deployable is True
    assert "deployable" in card.next_action.lower()


def test_report_card_confirmed_not_yet_deployable() -> None:
    card = report_card_from_row(
        {
            "family": "sleeve_a",
            "verdict": "PASS",
            "confirmed": True,
            "deployable": False,
            "n_trials": 2,
        }
    )
    assert card.deployable is False
    assert "incubation" in card.next_action.lower() or "papertrack" in card.next_action.lower()


def test_book_decay_inputs_wire_decay_monitor(tmp_path: Path) -> None:
    decision = pd.Timestamp("2026-01-01", tz="UTC")
    register_confirmed("patrol_a", decision_ts=decision, out_root=tmp_path)
    write_paper_returns("patrol_a", _returns("2026-01-01", 40), out_root=tmp_path)
    inputs = book_decay_inputs_from_papertrack(out_root=tmp_path)
    assert len(inputs) == 1
    assert inputs[0].book_id == "patrol_a"
    assert inputs[0].decision_ts == decision
    rep = DefaultDecayMonitor().evaluate(
        book_id=inputs[0].book_id,
        paper_returns=inputs[0].paper_returns,
        decision_ts=inputs[0].decision_ts,
    )
    assert rep.incubation_days is not None
    assert rep.incubation_days > 0


def test_scoreboard_includes_deployable_column() -> None:
    led = pd.DataFrame(
        [
            {
                "exp_id": "a1",
                "family": "fx_value",
                "verdict": "PASS",
                "sharpe": 0.8,
                "n_trials": 1,
                "gate_data_quality": "ok",
                "gate_truncation_invariance": "ok",
                "gate_deflated_sharpe": "ok",
                "gate_crowding": "ok",
                "deployable": True,
            },
            {
                "exp_id": "b1",
                "family": "fx_carry",
                "verdict": "PASS",
                "sharpe": 0.5,
                "n_trials": 1,
                "gate_data_quality": "ok",
                "gate_truncation_invariance": "ok",
                "gate_deflated_sharpe": "ok",
                "gate_crowding": "ok",
                "deployable": False,
            },
        ]
    )
    sb = scoreboard(led)
    assert "deployable" in sb.columns
    by_fam = dict(zip(sb["family"], sb["deployable"], strict=True))
    assert bool(by_fam["fx_value"]) is True
    assert bool(by_fam["fx_carry"]) is False


# qs-av1: compose incubation_returns via papertrack feed (no experiment→papertrack import).
