"""Seam 1 — ``quant.model.learners``: five supervised learners behind one ``fit_predict``.

The seam moved here from ``quant.macroflow.model`` (macroflow-private was the wrong place:
the cross-section work in qs-5acp needs the same learners). Two deepenings on the way in:
``pcr`` / ``pls`` kinds — the dimensionality-reduction answer to the k/n disease — and a
``sample_weight`` that every kind honours (de Prado's uniqueness weights for overlapping labels).
"""

from __future__ import annotations

import numpy as np
import pytest

from quant.model.learners import KINDS, FitResult, ModelSpec, fit_predict

NAMES = [f"f{i}" for i in range(6)]


def _linear(n: int = 1500, seed: int = 0, noise: float = 0.1) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    x = rng.normal(size=(n, 6))
    y = 2.0 * x[:, 0] - 1.0 * x[:, 1] + rng.normal(scale=noise, size=n)
    return x, y


def _two_direction(n: int = 1500, seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """Rank-2 signal whose two directions are the top two PCs *after* standardization: four
    of the six features are one correlated block (a single dominant PC), the other two are
    independent and carry the signal — so PCR k=1 sees only the block, k=2 still misses one."""
    rng = np.random.default_rng(seed)
    block = rng.normal(size=(n, 1)) + 0.1 * rng.normal(size=(n, 4))
    s0, s1 = rng.normal(size=n), rng.normal(size=n)
    x = np.column_stack([s0, s1, block])
    y = 2.0 * s0 - 1.0 * s1 + rng.normal(scale=0.01, size=n)
    return x, y


def test_the_five_kinds_are_declared() -> None:
    assert set(KINDS) == {"ridge", "pcr", "pls", "lightgbm", "mlp"}


def test_unknown_kind_is_rejected_at_construction() -> None:
    with pytest.raises(ValueError):
        ModelSpec("xgboost")


@pytest.mark.parametrize("kind", ["ridge", "pcr", "pls"])
def test_numpy_learners_recover_a_linear_signal(kind: str) -> None:
    x, y = _linear()
    res = fit_predict(ModelSpec(kind, {"n_components": 3}), x[:1200], y[:1200], x[1200:], NAMES)
    assert isinstance(res, FitResult)
    assert np.corrcoef(res.pred, y[1200:])[0, 1] > 0.9
    top = max(res.importance, key=res.importance.get)
    assert top in {"f0", "f1"}


def test_pcr_with_one_component_cannot_fit_a_two_direction_signal() -> None:
    """The point of PCR: fewer components = fewer degrees of freedom. k=1 on a rank-2 signal
    must be visibly worse than k=2 — otherwise n_components is not doing anything."""
    x, y = _two_direction()
    fits = {
        k: fit_predict(ModelSpec("pcr", {"n_components": k}), x[:1200], y[:1200], x[1200:], NAMES)
        for k in (1, 2, 3)
    }
    r = {k: np.corrcoef(f.pred, y[1200:])[0, 1] for k, f in fits.items()}
    assert r[3] > 0.95  # block + both signal directions
    assert r[1] < r[2] - 0.05 < r[3] - 0.05  # each extra component buys real fit


def test_pls_beats_pcr_when_the_signal_direction_has_low_variance() -> None:
    """PLS picks directions by covariance with y; PCR by variance of X alone. Bury the signal
    in a low-variance feature and PCR k=1 grabs the loud noise direction, PLS k=1 the signal."""
    # Features are standardized inside fit_predict, so "loud" cannot mean raw variance; it
    # means a correlated block that survives standardization as the dominant PC.
    rng = np.random.default_rng(3)
    n = 2000
    common = rng.normal(size=(n, 1))
    loud = common + 0.1 * rng.normal(size=(n, 4))  # one dominant PC, no relation to y
    quiet = rng.normal(size=(n, 2))  # independent; carries the signal
    x = np.hstack([loud, quiet])
    y = 3.0 * quiet[:, 0] + rng.normal(scale=0.05, size=n)
    pcr = fit_predict(ModelSpec("pcr", {"n_components": 1}), x[:1500], y[:1500], x[1500:], NAMES)
    pls = fit_predict(ModelSpec("pls", {"n_components": 1}), x[:1500], y[:1500], x[1500:], NAMES)
    r_pcr = abs(np.corrcoef(pcr.pred, y[1500:])[0, 1])
    r_pls = abs(np.corrcoef(pls.pred, y[1500:])[0, 1])
    assert r_pls > 0.9
    assert r_pcr < 0.5


def test_sample_weight_changes_the_ridge_fit_toward_the_upweighted_rows() -> None:
    """Two regimes with opposite slopes; weighting one regime to zero must recover ITS slope."""
    rng = np.random.default_rng(1)
    x = rng.normal(size=(1000, 6))
    y = np.where(np.arange(1000) < 500, 1.0, -1.0) * x[:, 0] + rng.normal(scale=0.05, size=1000)
    w_first = np.where(np.arange(1000) < 500, 1.0, 0.0)
    w_second = 1.0 - w_first
    probe = np.zeros((1, 6))
    probe[0, 0] = 1.0
    first = fit_predict(
        ModelSpec("ridge", {"alpha": 1e-6}), x, y, probe, NAMES, sample_weight=w_first
    )
    second = fit_predict(
        ModelSpec("ridge", {"alpha": 1e-6}), x, y, probe, NAMES, sample_weight=w_second
    )
    assert first.pred[0] == pytest.approx(1.0, abs=0.1)
    assert second.pred[0] == pytest.approx(-1.0, abs=0.1)


def test_uniform_sample_weight_is_the_unweighted_fit() -> None:
    x, y = _linear(n=600)
    base = fit_predict(ModelSpec("ridge"), x[:500], y[:500], x[500:], NAMES)
    same = fit_predict(
        ModelSpec("ridge"), x[:500], y[:500], x[500:], NAMES, sample_weight=np.full(500, 0.37)
    )
    np.testing.assert_allclose(base.pred, same.pred, rtol=1e-6)


def test_sample_weight_length_mismatch_is_an_error() -> None:
    x, y = _linear(n=100)
    with pytest.raises(ValueError):
        fit_predict(ModelSpec("ridge"), x[:80], y[:80], x[80:], NAMES, sample_weight=np.ones(79))


def test_lightgbm_honours_sample_weight() -> None:
    pytest.importorskip("lightgbm")
    rng = np.random.default_rng(2)
    x = rng.normal(size=(1200, 6))
    y = np.where(np.arange(1200) < 600, 1.0, -1.0) * x[:, 0] + rng.normal(scale=0.05, size=1200)
    w = np.where(np.arange(1200) < 600, 1.0, 0.0)
    probe = np.zeros((2, 6))
    probe[:, 0] = [2.0, -2.0]
    res = fit_predict(ModelSpec("lightgbm", {"rounds": 80}), x, y, probe, NAMES, sample_weight=w)
    assert res.pred[0] > 0.5 and res.pred[1] < -0.5  # first-regime slope, not the average (0)


def test_mlp_honours_sample_weight_on_cpu() -> None:
    pytest.importorskip("torch")
    rng = np.random.default_rng(4)
    x = rng.normal(size=(1200, 6))
    y = np.where(np.arange(1200) < 600, 1.0, -1.0) * x[:, 0] + rng.normal(scale=0.05, size=1200)
    w = np.where(np.arange(1200) < 600, 1.0, 0.0)
    probe = np.zeros((2, 6))
    probe[:, 0] = [2.0, -2.0]
    res = fit_predict(
        ModelSpec("mlp", {"epochs": 150, "hidden": 16}), x, y, probe, NAMES, sample_weight=w
    )
    assert res.pred[0] > 0.3 and res.pred[1] < -0.3


def test_macroflow_model_still_exports_the_seam() -> None:
    """Back-compat: research scripts import the learner seam from its old home."""
    from quant.macroflow import model as old

    assert old.fit_predict is fit_predict
    assert old.ModelSpec is ModelSpec
