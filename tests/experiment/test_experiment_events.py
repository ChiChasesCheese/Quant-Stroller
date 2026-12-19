"""Pure functions for event-market evaluation -- calibration/Brier/per-event after-fee P&L/Kelly.
All synthetic data, zero network."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from research.events import brier_score, calibration_table, event_pnl, kelly_fraction


def test_brier_perfect_forecast_is_zero_coin_flip_quarter() -> None:
    outcome = pd.Series([1.0, 0.0, 1.0, 0.0])
    assert brier_score(outcome, outcome) == 0.0
    assert brier_score(pd.Series([0.5] * 4), outcome) == pytest.approx(0.25)


def test_calibration_table_recovers_synthetic_bias() -> None:
    # synthetic world: events priced 0.1 actually occur at 0.2 (longshots underpriced), price
    # 0.9 -> 0.8
    rng = np.random.default_rng(7)
    price = pd.Series([0.1] * 500 + [0.9] * 500)
    outcome = pd.Series(
        np.concatenate([rng.binomial(1, 0.2, 500), rng.binomial(1, 0.8, 500)]).astype(float)
    )
    tab = calibration_table(price, outcome, bins=10)
    assert list(tab.columns) == ["bin_left", "bin_right", "n", "implied_mean", "realized_rate"]
    low = tab[np.isclose(tab["bin_left"], 0.1)].iloc[0]
    assert low["n"] == 500
    assert low["realized_rate"] == pytest.approx(0.2, abs=0.05)


def test_event_pnl_win_lose_and_fee() -> None:
    entry = pd.Series([0.5, 0.5, 0.25])
    outcome = pd.Series([1.0, 0.0, 1.0])
    gross = event_pnl(entry, outcome)
    assert gross.tolist() == pytest.approx([1.0, -1.0, 3.0])  # win (1-c)/c, lose -1
    net = event_pnl(entry, outcome, fee_bps=75.0)
    assert net.tolist() == pytest.approx([0.9925, -1.0075, 2.9925])


def test_kelly_fraction_edges() -> None:
    assert kelly_fraction(0.5, 0.5) == 0.0  # no edge, no bet
    assert kelly_fraction(1.0, 0.5) == 1.0  # certain event, full position
    assert kelly_fraction(0.6, 0.5) == pytest.approx(0.2)
    # negative edge clipped to 0 (no short side on the buy side)
    assert kelly_fraction(0.3, 0.5) == 0.0
    with pytest.raises(ValueError):
        kelly_fraction(0.5, 1.0)
