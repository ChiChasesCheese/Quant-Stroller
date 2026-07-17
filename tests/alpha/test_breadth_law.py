"""Tests-as-spec for the Fundamental Law of Active Management (Grinold-Kahn).

IR = TC · IC · √Breadth. The math case behind the Citadel/WorldQuant breadth philosophy:
edge comes from combining many weak, low-correlation signals. IC is forecasting skill
(cross-sectional corr of forecast vs realized), Breadth the number of independent bets, and
TC the transfer coefficient — how much of the ideal portfolio survives real-world
constraints (long-only, turnover, caps). The realized tracking-error IR already lives in
`backtest.benchmark`; this is the *theoretical* decomposition.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.breadth import (
    fundamental_law,
    information_coefficient,
    transfer_coefficient,
)


def _panel(rows: list[list[float]], names: list[str]) -> pd.DataFrame:
    idx = pd.date_range("2020-01-01", periods=len(rows), freq="D")
    return pd.DataFrame(rows, index=idx, columns=names)


# ---- information_coefficient ------------------------------------------------


def test_perfect_forecast_has_ic_one() -> None:
    names = list("abcd")
    realized = _panel([[1.0, 2.0, 3.0, 4.0], [4.0, 3.0, 2.0, 1.0]], names)
    ic = information_coefficient(realized, realized)
    assert abs(ic - 1.0) < 1e-9


def test_inverted_forecast_has_ic_minus_one() -> None:
    names = list("abcd")
    realized = _panel([[1.0, 2.0, 3.0, 4.0]], names)
    ic = information_coefficient(-realized, realized)
    assert abs(ic + 1.0) < 1e-9


def test_spearman_is_one_under_a_monotone_transform_but_pearson_is_not() -> None:
    names = list("abcd")
    realized = _panel([[1.0, 2.0, 3.0, 4.0]], names)
    forecast = realized**3  # strictly monotone, nonlinear
    assert abs(information_coefficient(forecast, realized, method="spearman") - 1.0) < 1e-9
    assert information_coefficient(forecast, realized, method="pearson") < 0.99


def test_degenerate_rows_are_skipped_not_crashed() -> None:
    names = list("abc")
    realized = _panel([[1.0, 2.0, 3.0], [5.0, 5.0, 5.0]], names)  # 2nd row constant
    forecast = _panel([[1.0, 2.0, 3.0], [9.0, 1.0, 4.0]], names)
    ic = information_coefficient(forecast, realized)
    assert abs(ic - 1.0) < 1e-9  # only the first (well-defined) row contributes


# ---- transfer_coefficient ---------------------------------------------------


def _cov(corr: np.ndarray, vols: list[float], names: list[str]) -> pd.DataFrame:
    d = np.diag(vols)
    return pd.DataFrame(d @ corr @ d, index=names, columns=names)


def test_tc_is_one_when_actual_is_a_positive_scaling_of_ideal() -> None:
    names = list("abc")
    cov = _cov(np.eye(3), [0.1, 0.2, 0.15], names)
    ideal = pd.Series([0.4, -0.3, 0.2], index=names)
    actual = 0.5 * ideal  # constraints only scaled it down, didn't distort direction
    assert abs(transfer_coefficient(actual, ideal, cov) - 1.0) < 1e-9


def test_tc_is_zero_for_risk_orthogonal_portfolios() -> None:
    names = ["a", "b"]
    cov = _cov(np.eye(2), [0.1, 0.1], names)
    actual = pd.Series([1.0, 0.0], index=names)
    ideal = pd.Series([0.0, 1.0], index=names)
    assert abs(transfer_coefficient(actual, ideal, cov)) < 1e-9


def test_tc_is_bounded_in_minus_one_to_one() -> None:
    names = list("abcd")
    rng = np.random.default_rng(1)
    a = rng.normal(size=(4, 4))
    cov = pd.DataFrame(a @ a.T + np.eye(4), index=names, columns=names)
    for _ in range(5):
        actual = pd.Series(rng.normal(size=4), index=names)
        ideal = pd.Series(rng.normal(size=4), index=names)
        tc = transfer_coefficient(actual, ideal, cov)
        assert -1.0 - 1e-9 <= tc <= 1.0 + 1e-9


def test_tc_nan_on_a_degenerate_zero_risk_portfolio() -> None:
    names = ["a", "b"]
    cov = _cov(np.eye(2), [0.1, 0.1], names)
    flat = pd.Series([0.0, 0.0], index=names)
    assert np.isnan(transfer_coefficient(flat, pd.Series([0.3, 0.2], index=names), cov))


# ---- fundamental_law --------------------------------------------------------


def test_law_is_tc_times_ic_times_sqrt_breadth() -> None:
    assert abs(fundamental_law(0.05, 100) - 0.05 * 10.0) < 1e-12  # TC defaults to 1
    assert abs(fundamental_law(0.05, 100, transfer_coefficient=0.6) - 0.6 * 0.05 * 10.0) < 1e-12


def test_quadrupling_breadth_doubles_ir() -> None:
    base = fundamental_law(0.05, 100)
    assert abs(fundamental_law(0.05, 400) - 2.0 * base) < 1e-12


def test_zero_transfer_coefficient_kills_the_ir() -> None:
    assert fundamental_law(0.05, 100, transfer_coefficient=0.0) == 0.0


def test_negative_breadth_is_rejected() -> None:
    try:
        fundamental_law(0.05, -1)
    except ValueError:
        return
    raise AssertionError("expected ValueError on negative breadth")
