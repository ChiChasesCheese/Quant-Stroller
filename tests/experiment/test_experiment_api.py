"""The quant.experiment package exposes the disciplined-research toolkit as one public API."""

from __future__ import annotations

import quant.experiment as exp


def test_public_api_exports_the_full_disciplined_toolkit() -> None:
    expected = {
        "run_experiment",
        "sweep",
        "sweep_and_pbo",
        "best",
        "scoreboard",
        "load_ledger",
        "record",
        "breakeven_sharpe",
        "max_trials",
        "probability_of_backtest_overfitting",
        "probabilistic_sharpe_ratio",
        "expected_max_sharpe",
    }
    assert expected <= set(exp.__all__)
    for name in expected:
        assert callable(getattr(exp, name)), name


def test_exports_are_the_same_objects_as_their_modules() -> None:
    from quant.experiment.ledger import scoreboard
    from quant.experiment.overfitting import probability_of_backtest_overfitting
    from quant.experiment.stats import breakeven_sharpe

    assert exp.scoreboard is scoreboard
    assert exp.breakeven_sharpe is breakeven_sharpe
    assert exp.probability_of_backtest_overfitting is probability_of_backtest_overfitting
