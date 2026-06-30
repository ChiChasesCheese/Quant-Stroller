"""Tests-as-spec for the diversification metrics — 'diversification is the product', quantified."""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.portfolio.construction import (
    diversification_ratio,
    effective_number_of_bets,
    risk_parity,
)


def _cov(corr: np.ndarray, vols: list[float], names: list[str]) -> pd.DataFrame:
    d = np.diag(vols)
    return pd.DataFrame(d @ corr @ d, index=names, columns=names)


def test_enb_of_a_risk_parity_book_is_the_asset_count() -> None:
    names = list("abcd")
    rng = np.random.default_rng(0)
    a = rng.normal(0, 1, (4, 4))
    cov = pd.DataFrame(a @ a.T + np.eye(4), index=names, columns=names)
    enb = effective_number_of_bets(risk_parity(cov), cov)
    assert abs(enb - 4.0) < 1e-4  # equal risk contributions -> N independent bets


def test_enb_of_a_concentrated_book_is_near_one() -> None:
    names = list("abc")
    cov = _cov(np.eye(3), [0.1, 0.1, 0.1], names)
    enb = effective_number_of_bets(pd.Series([1.0, 0.0, 0.0], index=names), cov)
    assert abs(enb - 1.0) < 1e-9  # all risk in one position


def test_diversification_ratio_uncorrelated_is_sqrt_n() -> None:
    names = list("abcd")
    cov = _cov(np.eye(4), [0.1, 0.1, 0.1, 0.1], names)
    dr = diversification_ratio(pd.Series(0.25, index=names), cov)
    assert abs(dr - 2.0) < 1e-9  # sqrt(4) for 4 equal, uncorrelated, equal-weight assets


def test_diversification_ratio_perfectly_correlated_is_one() -> None:
    names = ["a", "b"]
    cov = _cov(np.ones((2, 2)), [0.1, 0.1], names)  # corr = 1
    dr = diversification_ratio(pd.Series([0.5, 0.5], index=names), cov)
    assert abs(dr - 1.0) < 1e-9  # no diversification benefit


def test_metrics_are_zero_on_a_degenerate_book() -> None:
    cov = pd.DataFrame(np.zeros((2, 2)), index=["a", "b"], columns=["a", "b"])
    w = pd.Series([0.5, 0.5], index=["a", "b"])
    assert effective_number_of_bets(w, cov) == 0.0
    assert diversification_ratio(w, cov) == 0.0
