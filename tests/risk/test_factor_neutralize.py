"""Tests-as-spec for multi-factor portfolio neutralization (the construction side of the model).

`factor_risk_decomposition` *measures* a book's factor risk; this *constructs* a book without
it: project a weight vector orthogonal to every factor-loading column at once, so B'w = 0 for
all factors simultaneously. Distinct from `alpha.features.neutralize` (single factor, on a
signal panel, sequential — which leaves residual exposure when factors are correlated).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.portfolio.factor_risk import (
    factor_neutralize,
    factor_risk_decomposition,
    fit_factor_risk_model,
)


def _model_and_loadings() -> tuple[pd.DataFrame, pd.DataFrame]:
    rng = np.random.default_rng(0)
    t, n, k = 4000, 6, 2
    idx = pd.date_range("2010-01-01", periods=t, freq="B")
    fac = pd.DataFrame(rng.normal(0, 0.02, (t, k)), index=idx, columns=["f0", "f1"])
    loadings = rng.normal(0, 1, (n, k))
    rets = pd.DataFrame(
        fac.to_numpy() @ loadings.T + rng.normal(0, 0.01, (t, n)),
        index=idx,
        columns=[f"s{i}" for i in range(n)],
    )
    return rets, fac


def test_neutralized_book_has_zero_factor_exposure() -> None:
    rets, fac = _model_and_loadings()
    m = fit_factor_risk_model(rets, fac)
    w = pd.Series([0.4, -0.2, 0.3, 0.1, -0.1, 0.5], index=rets.columns)
    wn = factor_neutralize(w, m.loadings)
    exposure = m.loadings.to_numpy().T @ wn.reindex(m.loadings.index).to_numpy()
    assert np.allclose(exposure, 0.0, atol=1e-9)  # B' w_neutral == 0 for every factor


def test_is_idempotent() -> None:
    rets, fac = _model_and_loadings()
    m = fit_factor_risk_model(rets, fac)
    w = pd.Series([0.4, -0.2, 0.3, 0.1, -0.1, 0.5], index=rets.columns)
    once = factor_neutralize(w, m.loadings)
    twice = factor_neutralize(once, m.loadings)
    assert np.allclose(once.to_numpy(), twice.to_numpy(), atol=1e-12)


def test_already_neutral_book_is_unchanged() -> None:
    rets, fac = _model_and_loadings()
    m = fit_factor_risk_model(rets, fac)
    w = pd.Series([0.4, -0.2, 0.3, 0.1, -0.1, 0.5], index=rets.columns)
    wn = factor_neutralize(w, m.loadings)
    assert np.allclose(factor_neutralize(wn, m.loadings).to_numpy(), wn.to_numpy(), atol=1e-12)


def test_decomposition_confirms_zero_factor_risk() -> None:
    rets, fac = _model_and_loadings()
    m = fit_factor_risk_model(rets, fac)
    w = pd.Series([0.4, -0.2, 0.3, 0.1, -0.1, 0.5], index=rets.columns)
    d = factor_risk_decomposition(factor_neutralize(w, m.loadings), m)
    assert d.factor_variance < 1e-12  # construction kills exactly what the report measures
    assert d.factor_fraction < 1e-6


def test_neutralization_only_removes_the_factor_part() -> None:
    # the neutralized weights are the orthogonal projection: re-adding the removed factor
    # component recovers the original
    rets, fac = _model_and_loadings()
    m = fit_factor_risk_model(rets, fac)
    w = pd.Series([0.4, -0.2, 0.3, 0.1, -0.1, 0.5], index=rets.columns)
    wn = factor_neutralize(w, m.loadings)
    removed = w - wn  # lies in the column space of B
    b = m.loadings.to_numpy()
    # the removed part is fully spanned by B (residual of regressing it on B is ~0)
    resid = removed.to_numpy() - b @ np.linalg.lstsq(b, removed.to_numpy(), rcond=None)[0]
    assert np.allclose(resid, 0.0, atol=1e-9)


def test_collinear_loadings_do_not_crash() -> None:
    names = [f"s{i}" for i in range(4)]
    loadings = pd.DataFrame(
        [[1.0, 1.0], [2.0, 2.0], [0.5, 0.5], [-1.0, -1.0]],  # f1 == f0 (singular B'B)
        index=names,
        columns=["f0", "f1"],
    )
    w = pd.Series([0.3, -0.1, 0.4, 0.2], index=names)
    wn = factor_neutralize(w, loadings)
    assert np.isfinite(wn.to_numpy()).all()
    assert abs(float(loadings.to_numpy()[:, 0] @ wn.to_numpy())) < 1e-9  # still neutral to f0
