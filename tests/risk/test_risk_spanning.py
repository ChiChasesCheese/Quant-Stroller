"""Spec for time-series factor spanning regression (Citadel-PRD F3, time-series complement).

``attribute_pnl`` is a *cross-sectional* (Barra) attribution: each day it regresses the
cross-section of returns on exposures. For a book concentrated in the extreme of a
characteristic (e.g. a micro-cap sleeve at the bottom of the size distribution), that lens
structurally mis-assigns the pervasive factor premium to "specific" — the OLS cross-sectional
fit, weighting all names equally, cannot absorb the extreme tail, so the common tail premium
leaks into the held names' residual. ``spanning_regression`` is the *time-series* (Fama-French)
lens: it regresses the book's realized return series on factor *return* series and reports the
annualized alpha, its t-stat, the betas, and R². High R² + insignificant alpha = the book is
spanned by the factors (no unexplained edge); a significant alpha is the honest residual.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.risk.spanning import spanning_regression


def _factors(n: int = 1000, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2015-01-01", periods=n, freq="B", tz="UTC")
    return pd.DataFrame(
        {
            "MKT": rng.normal(0.0003, 0.010, n),
            "SMB": rng.normal(0.0002, 0.006, n),
            "HML": rng.normal(0.0, 0.005, n),
        },
        index=idx,
    )


def test_pure_factor_combo_has_zero_alpha_and_recovers_betas() -> None:
    # a book that is EXACTLY 0.8*MKT + 1.5*SMB (no noise) is fully spanned: alpha ~ 0, R^2 = 1
    f = _factors()
    book = 0.8 * f["MKT"] + 1.5 * f["SMB"]
    res = spanning_regression(book, f)
    assert res.r2 > 0.9999
    assert abs(res.alpha_annual) < 1e-6
    assert res.betas["MKT"] == pytest.approx(0.8, abs=1e-6)
    assert res.betas["SMB"] == pytest.approx(1.5, abs=1e-6)
    assert res.betas["HML"] == pytest.approx(0.0, abs=1e-6)


def test_constant_drift_shows_up_as_significant_alpha() -> None:
    # factor combo + a steady daily drift -> alpha = drift (annualized), large t-stat
    f = _factors()
    drift = 0.0004  # per day
    book = 0.5 * f["MKT"] + drift
    res = spanning_regression(f["MKT"].to_frame().assign(x=book)["x"], f, periods_per_year=252)
    assert res.alpha_annual == pytest.approx(drift * 252, rel=1e-6)
    assert res.alpha_t > 5  # a clean constant drift is highly significant


def test_pure_noise_is_uncorrelated_with_factors() -> None:
    # returns independent of the factors: betas ~ 0, R^2 ~ 0 (identity is factor-free, not spanned)
    f = _factors()
    rng = np.random.default_rng(42)
    book = pd.Series(rng.normal(0.0005, 0.02, len(f)), index=f.index)
    res = spanning_regression(book, f)
    assert res.r2 < 0.05
    assert abs(res.betas["MKT"]) < 0.3
    assert abs(res.betas["SMB"]) < 0.6  # tiny spurious loadings only


def test_cost_drag_nets_out_of_alpha() -> None:
    # subtracting a per-period cost lowers alpha by exactly the annualized mean cost
    f = _factors()
    book = 0.7 * f["SMB"] + 0.0003
    cost = pd.Series(0.0001, index=f.index)  # 1bp/day
    gross = spanning_regression(book, f)
    net = spanning_regression(book, f, cost_per_period=cost)
    assert (gross.alpha_annual - net.alpha_annual) == pytest.approx(0.0001 * 252, rel=1e-6)
    # betas unchanged by a constant cost
    assert net.betas["SMB"] == pytest.approx(gross.betas["SMB"], abs=1e-9)


def test_alignment_drops_unmatched_and_nan_rows() -> None:
    # book and factors on partly-disjoint indices + a NaN -> regression uses the overlap only
    f = _factors(n=500)
    book = (0.5 * f["MKT"]).iloc[100:400].copy()
    book.iloc[5] = np.nan
    res = spanning_regression(book, f)
    assert res.n == 300 - 1  # overlap minus the NaN row


def test_summary_reports_span_flag() -> None:
    # a spanned book (insignificant alpha) is flagged spanned; a drift book is not
    f = _factors()
    # a book that is exactly a factor combo is spanned (degenerate perfect fit -> alpha ~ 0);
    # a factor combo + a steady drift is not (a large, significant alpha).
    spanned = spanning_regression(1.0 * f["MKT"] + 0.9 * f["HML"], f)
    assert spanned.is_spanned
    drift = spanning_regression(1.0 * f["MKT"] + 0.001, f)
    assert not drift.is_spanned  # +25%/yr drift is large & significant


def test_spanning_regression_rejects_too_few_observations() -> None:
    # n_factors+1 regressors (incl. intercept) need at least n_factors+2 rows.
    f = _factors(n=3)
    book = 0.5 * f["MKT"]
    with pytest.raises(ValueError, match="spanning_regression needs at least"):
        spanning_regression(book, f)
