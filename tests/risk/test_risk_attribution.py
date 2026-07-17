"""Spec for realized-PnL attribution (Citadel-PRD F3).

"The attribution of risk numbers matters as much as the numbers themselves." A confirmed
strategy's ledger says *whether* it passed; attribution says *what it was actually betting on
and why it made money*. Reusing the F1 factor model, ``attribute_pnl`` splits a book's
realized per-period PnL into a factor part (the exposure we carried times the realized factor
return) and a specific (idiosyncratic) residual — and further, per factor.

Convention matches the engines: the weight formed on date ``t-1`` earns the return on ``t``
(``held = weights.shift(1)``). Factor and specific PnL sum to total by construction.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.risk import FactorModel, style_exposures
from quant.risk.attribution import attribute_pnl


def _factor_world(seed: int = 0, n_names: int = 30, n_dates: int = 600, noise: float = 0.0):
    """Constant-in-time exposures B; returns r = B f (+ optional specific noise)."""
    rng = np.random.default_rng(seed)
    names = [f"N{i:02d}" for i in range(n_names)]
    dates = pd.date_range("2017-01-01", periods=n_dates, freq="B", tz="UTC")
    b = np.column_stack([rng.uniform(0.5, 1.5, n_names), rng.uniform(-1, 1, n_names)])
    f = rng.standard_normal((n_dates, 2)) * np.array([0.01, 0.007])
    e = rng.standard_normal((n_dates, n_names)) * noise
    r = f @ b.T + e
    returns = pd.DataFrame(r, index=dates, columns=names)
    exposures = {
        "f0": pd.DataFrame(np.tile(b[:, 0], (n_dates, 1)), index=dates, columns=names),
        "f1": pd.DataFrame(np.tile(b[:, 1], (n_dates, 1)), index=dates, columns=names),
    }
    return returns, exposures, names


def test_factor_plus_specific_equals_total() -> None:
    returns, exposures, names = _factor_world(seed=1, noise=0.01)
    fm = FactorModel.fit(returns, exposures)
    w = pd.DataFrame(
        np.random.default_rng(2).standard_normal(returns.shape), index=returns.index, columns=names
    )
    attr = attribute_pnl(w, returns, fm)
    # factor + specific == total, per date (residual definition).
    diff = (attr.factor + attr.specific - attr.total).abs()
    assert float(diff.max()) < 1e-10


def test_by_factor_sums_to_factor_pnl() -> None:
    returns, exposures, names = _factor_world(seed=3, noise=0.005)
    fm = FactorModel.fit(returns, exposures)
    w = pd.DataFrame(
        np.random.default_rng(4).standard_normal(returns.shape), index=returns.index, columns=names
    )
    attr = attribute_pnl(w, returns, fm)
    assert np.allclose((attr.by_factor.sum(axis=1) - attr.factor).to_numpy(), 0.0, atol=1e-10)


def test_pure_factor_world_has_zero_specific() -> None:
    # No idiosyncratic noise + constant exposures -> all PnL is factor, specific ~ 0.
    returns, exposures, names = _factor_world(seed=5, noise=0.0)
    fm = FactorModel.fit(returns, exposures)
    w = pd.DataFrame(
        np.random.default_rng(6).standard_normal(returns.shape), index=returns.index, columns=names
    )
    attr = attribute_pnl(w, returns, fm)
    assert np.allclose(attr.specific.dropna().to_numpy(), 0.0, atol=1e-8)
    s = attr.summary()
    assert abs(s["specific"]) < 1e-6
    assert s["factor"] == pytest.approx(s["total"], rel=1e-6)


def test_summary_shares_and_totals() -> None:
    returns, exposures, names = _factor_world(seed=7, noise=0.01)
    fm = FactorModel.fit(returns, exposures)
    w = pd.DataFrame(
        np.random.default_rng(8).standard_normal(returns.shape), index=returns.index, columns=names
    )
    attr = attribute_pnl(w, returns, fm)
    s = attr.summary()
    assert set(s) >= {"total", "factor", "specific", "by_factor", "factor_share"}
    assert s["factor"] + s["specific"] == pytest.approx(s["total"], rel=1e-9)
    assert isinstance(s["by_factor"], pd.Series)
    assert list(s["by_factor"].index) == fm.factor_names


def test_uses_lagged_weights_no_lookahead() -> None:
    # PnL on the first date must be 0 (no position was held before it).
    returns, exposures, names = _factor_world(seed=9, noise=0.01)
    fm = FactorModel.fit(returns, exposures)
    w = pd.DataFrame(1.0 / len(names), index=returns.index, columns=names)
    attr = attribute_pnl(w, returns, fm)
    assert attr.total.iloc[0] == pytest.approx(0.0, abs=1e-12)


def test_attribution_on_real_style_exposures() -> None:
    rng = np.random.default_rng(10)
    n_names, n_dates = 40, 700
    names = [f"N{i:02d}" for i in range(n_names)]
    dates = pd.date_range("2016-01-01", periods=n_dates, freq="B", tz="UTC")
    close = pd.DataFrame(
        100.0 * np.exp(np.cumsum(rng.standard_normal((n_dates, n_names)) * 0.012, axis=0)),
        index=dates,
        columns=names,
    )
    returns = close.pct_change(fill_method=None)
    ex = style_exposures(close, standardize=True)
    fm = FactorModel.fit(returns, ex)
    w = pd.DataFrame(rng.standard_normal((n_dates, n_names)), index=dates, columns=names)
    attr = attribute_pnl(w, returns, fm)
    diff = (attr.factor + attr.specific - attr.total).abs()
    assert float(diff.max()) < 1e-9
    assert np.isfinite(attr.summary()["total"])
