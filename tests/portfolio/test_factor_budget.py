"""Tests-as-spec for the factor exposure *budget* cap (bounded, not fully neutralized).

`factor_neutralize` zeroes every factor exposure (``B'w = 0``); the budget cap instead
projects the book onto the box ``{w : |B'w| <= c}`` — keep a bounded, *intentional*
exposure (Grinold-Kahn / Barra active-risk control) with the minimal-L2 adjustment.
Spec points:

1. post-projection ``|B'w| <= budget`` elementwise, on several seeded shapes;
2. ``budget=0`` reproduces `factor_neutralize` exactly;
3. the result is the L2-closest feasible point (verified against an exact KKT
   enumeration on a small instance — dependency-free brute force);
4. a book already inside the box is returned unchanged;
5. the ``construct=`` hook flavor keeps the exposure series inside the band every date.
"""

from __future__ import annotations

import itertools

import numpy as np
import pandas as pd
import pytest

from quant.portfolio.factor_risk import (
    factor_budget,
    factor_budget_cap,
    factor_neutralize,
)


def _loadings(n: int, k: int, *, seed: int = 0, correlated: bool = False) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    b = rng.normal(0.0, 1.0, (n, k))
    if correlated and k > 1:
        # make the columns strongly correlated (hard case for naive cyclic projection)
        for j in range(1, k):
            b[:, j] = 0.9 * b[:, 0] + 0.1 * b[:, j]
    return pd.DataFrame(b, index=[f"s{i}" for i in range(n)], columns=[f"f{j}" for j in range(k)])


def _tilted_book(loadings: pd.DataFrame, *, sigmas: float = 2.0, seed: int = 1) -> pd.Series:
    """A book with a deliberate +``sigmas``-cross-sectional-sigma tilt on the first factor."""
    rng = np.random.default_rng(seed)
    b0 = loadings.to_numpy(dtype=float)[:, 0]
    base = pd.Series(rng.normal(0.0, 0.2, len(loadings)), index=loadings.index)
    neutral = factor_neutralize(base, loadings)
    tilt = sigmas * b0 / float(b0 @ b0) * float(np.std(b0))  # exposure = sigmas * std(b0)
    return neutral + pd.Series(tilt, index=loadings.index)


def _exact_projection(w: np.ndarray, b: np.ndarray, caps: np.ndarray) -> np.ndarray:
    """Exact L2 projection onto ``{x : |b' x| <= caps}`` by KKT active-set enumeration."""
    k = b.shape[1]
    best: tuple[float, np.ndarray] | None = None
    for r in range(k + 1):
        for combo in itertools.combinations(range(k), r):
            for signs in itertools.product([1.0, -1.0], repeat=r):
                ba = b[:, list(combo)]
                target = np.array([s * caps[j] for s, j in zip(signs, combo, strict=True)])
                gram = ba.T @ ba
                if r and np.linalg.matrix_rank(gram) < r:
                    continue
                x = w - ba @ np.linalg.solve(gram, ba.T @ w - target) if r else w.copy()
                if np.all(np.abs(b.T @ x) <= caps + 1e-9):
                    dist = float(np.sum((x - w) ** 2))
                    if best is None or dist < best[0]:
                        best = (dist, x)
    assert best is not None
    return best[1]


# ---------------------------------------------------------------- 1. budget respected


@pytest.mark.parametrize(
    ("n", "k", "correlated"),
    [(12, 3, False), (8, 1, False), (6, 2, True)],
    ids=["n12k3", "k1", "correlated"],
)
def test_budget_respected_elementwise(n: int, k: int, correlated: bool) -> None:
    loadings = _loadings(n, k, seed=7, correlated=correlated)
    w = _tilted_book(loadings, sigmas=3.0, seed=11)
    cap = 0.25
    out = factor_budget_cap(w, loadings, cap)
    exposure = loadings.to_numpy(dtype=float).T @ out.to_numpy(dtype=float)
    assert np.all(np.abs(exposure) <= cap + 1e-8)


def test_two_sigma_tilt_book_is_capped_at_half() -> None:
    # deliberate +2-sigma single-factor tilt, 3 factors, cap 0.5 → budget respected + minimal
    loadings = _loadings(9, 3, seed=3)
    w = _tilted_book(loadings, sigmas=2.0, seed=5)
    caps = np.full(3, 0.5)
    out = factor_budget_cap(w, loadings, 0.5)
    b = loadings.to_numpy(dtype=float)
    exposure = b.T @ out.to_numpy(dtype=float)
    assert np.all(np.abs(exposure) <= 0.5 + 1e-8)
    exact = _exact_projection(w.reindex(loadings.index).to_numpy(dtype=float), b, caps)
    assert np.allclose(out.to_numpy(dtype=float), exact, atol=1e-6)


def test_per_factor_budget_mapping() -> None:
    loadings = _loadings(10, 3, seed=13)
    w = _tilted_book(loadings, sigmas=2.5, seed=17)
    budget = {"f0": 0.1, "f1": 0.4, "f2": 0.05}
    out = factor_budget_cap(w, loadings, budget)
    exposure = loadings.to_numpy(dtype=float).T @ out.to_numpy(dtype=float)
    caps = np.array([budget[f] for f in loadings.columns])
    assert np.all(np.abs(exposure) <= caps + 1e-8)


# ------------------------------------------------------- 2. budget=0 == full neutralize


def test_zero_budget_reproduces_factor_neutralize() -> None:
    loadings = _loadings(9, 3, seed=3)
    w = _tilted_book(loadings, sigmas=2.0, seed=5)
    capped = factor_budget_cap(w, loadings, 0.0)
    neutral = factor_neutralize(w, loadings)
    assert np.allclose(capped.to_numpy(), neutral.to_numpy(), atol=1e-9)


def test_zero_budget_matches_neutralize_with_correlated_columns() -> None:
    loadings = _loadings(6, 2, seed=19, correlated=True)
    w = _tilted_book(loadings, sigmas=2.0, seed=23)
    capped = factor_budget_cap(w, loadings, 0.0)
    neutral = factor_neutralize(w, loadings)
    assert np.allclose(capped.to_numpy(), neutral.to_numpy(), atol=1e-9)


# ---------------------------------------------------------------- 3. minimal distortion


def test_minimal_l2_distortion_vs_exact_kkt_solve() -> None:
    loadings = _loadings(5, 2, seed=29, correlated=True)
    w = _tilted_book(loadings, sigmas=2.0, seed=31)
    budget = {"f0": 0.15, "f1": 0.3}
    out = factor_budget_cap(w, loadings, budget)
    caps = np.array([budget[f] for f in loadings.columns])
    exact = _exact_projection(
        w.reindex(loadings.index).to_numpy(dtype=float),
        loadings.to_numpy(dtype=float),
        caps,
    )
    assert np.allclose(out.to_numpy(dtype=float), exact, atol=1e-6)


def test_idempotent() -> None:
    loadings = _loadings(8, 2, seed=37)
    w = _tilted_book(loadings, sigmas=2.0, seed=41)
    once = factor_budget_cap(w, loadings, 0.2)
    twice = factor_budget_cap(once, loadings, 0.2)
    assert np.allclose(once.to_numpy(), twice.to_numpy(), atol=1e-9)


# --------------------------------------------------------------------------- 4. no-op


def test_book_inside_the_box_is_returned_unchanged() -> None:
    loadings = _loadings(7, 3, seed=43)
    rng = np.random.default_rng(47)
    w = pd.Series(rng.normal(0.0, 0.1, 7), index=loadings.index)
    exposure = np.abs(loadings.to_numpy(dtype=float).T @ w.to_numpy(dtype=float))
    cap = float(exposure.max()) * 2.0 + 1.0  # comfortably inside
    out = factor_budget_cap(w, loadings, cap)
    assert np.allclose(out.to_numpy(), w.to_numpy(), atol=1e-12)


# ------------------------------------------------------------------------- validation


def test_negative_budget_raises() -> None:
    loadings = _loadings(5, 2, seed=53)
    w = pd.Series(np.ones(5), index=loadings.index)
    with pytest.raises(ValueError, match="budget"):
        factor_budget_cap(w, loadings, -0.1)


def test_unknown_factor_in_mapping_raises() -> None:
    loadings = _loadings(5, 2, seed=53)
    w = pd.Series(np.ones(5), index=loadings.index)
    with pytest.raises(ValueError, match="unknown"):
        factor_budget_cap(w, loadings, {"f0": 0.1, "nope": 0.2})


def test_missing_factor_in_mapping_is_uncapped() -> None:
    loadings = _loadings(8, 2, seed=59)
    w = _tilted_book(loadings, sigmas=2.0, seed=61)
    out = factor_budget_cap(w, loadings, {"f0": 0.0})  # f1 left free
    b = loadings.to_numpy(dtype=float)
    exposure = b.T @ out.to_numpy(dtype=float)
    assert abs(exposure[0]) <= 1e-8


# -------------------------------------------------------------- 5. construct-hook flavor


def test_construct_hook_keeps_exposure_inside_band_every_date() -> None:
    loadings = _loadings(6, 3, seed=67)
    rng = np.random.default_rng(71)
    idx = pd.date_range("2024-01-01", periods=10, freq="B")
    b0 = loadings.to_numpy(dtype=float)[:, 0]
    rows = []
    for t in range(10):
        base = rng.normal(0.0, 0.2, 6)
        rows.append(base + (0.5 + 0.2 * t) * b0)  # growing deliberate tilt
    weights = pd.DataFrame(rows, index=idx, columns=loadings.index)
    construct = factor_budget(loadings, 0.3)
    out = construct(weights, {})
    assert isinstance(out, pd.DataFrame)
    assert out.shape == weights.shape
    assert list(out.columns) == list(weights.columns)
    exposures = out.to_numpy(dtype=float) @ loadings.to_numpy(dtype=float)  # dates x factors
    assert np.all(np.abs(exposures) <= 0.3 + 1e-8)


def test_construct_hook_leaves_names_without_loadings_untouched() -> None:
    loadings = _loadings(4, 2, seed=73)
    idx = pd.date_range("2024-01-01", periods=3, freq="B")
    cols = [*loadings.index, "no_loading"]
    rng = np.random.default_rng(79)
    weights = pd.DataFrame(rng.normal(0.0, 1.0, (3, 5)), index=idx, columns=cols)
    construct = factor_budget(loadings, 0.1)
    out = construct(weights, {})
    assert np.allclose(out["no_loading"].to_numpy(), weights["no_loading"].to_numpy())
    sub = out[list(loadings.index)].to_numpy(dtype=float) @ loadings.to_numpy(dtype=float)
    assert np.all(np.abs(sub) <= 0.1 + 1e-8)


def test_construct_hook_fills_nan_weights_as_zero() -> None:
    loadings = _loadings(4, 1, seed=83)
    idx = pd.date_range("2024-01-01", periods=2, freq="B")
    weights = pd.DataFrame(1.0, index=idx, columns=loadings.index)
    weights.iloc[0, 0] = np.nan
    construct = factor_budget(loadings, 1000.0)  # inside the box → only NaN handling visible
    out = construct(weights, {})
    assert out.iloc[0, 0] == 0.0
    assert not out.isna().to_numpy().any()


# ------------------------------------------------- 6. dollar-neutrality under the projection


def _held_subset_book(n_universe: int = 200, n_held: int = 60) -> tuple[pd.Series, pd.DataFrame]:
    """A dollar-neutral book on a HELD SUBSET, with loadings z-scored over the FULL universe.

    This is the shape every cross-sectional L/S sleeve has: exposures are standardized on the
    whole cross-section, then reindexed to the names actually held. Zero mean over the
    universe does NOT survive that reindex — the held subset's loading column has a nonzero
    mean, which is exactly what leaks into ``sum(w)``."""
    rng = np.random.default_rng(101)
    names = [f"s{i}" for i in range(n_universe)]
    raw_beta = pd.Series(rng.normal(1.0, 0.35, n_universe), index=names)
    z = (raw_beta - raw_beta.mean()) / raw_beta.std(ddof=0)  # zero mean over the FULL universe
    signal = pd.Series(rng.normal(0.0, 1.0, n_universe), index=names)
    k = n_held // 2
    longs, shorts = signal.nlargest(k).index, signal.nsmallest(k).index
    held = [*longs, *shorts]
    w = pd.Series(0.0, index=held, dtype=float)
    w.loc[longs] = 0.5 / k
    w.loc[shorts] = -0.5 / k  # gross 1.0, dollar-neutral by construction
    return w, z.reindex(held).to_frame("beta")


def test_projection_on_non_demeaned_loadings_breaks_dollar_neutrality() -> None:
    # Reproduction of the audit finding: the beta box is applied with the universe-z-scored
    # loading column restricted to the held names. That column is no longer zero-mean, so the
    # projection w -> w - lambda*b moves sum(w) by -lambda*sum(b) and the book stops being
    # dollar-neutral — silently, since the exposure cap it was asked for IS satisfied.
    w, loadings = _held_subset_book()
    assert abs(float(w.sum())) < 1e-15  # dollar-neutral going in
    assert abs(float(loadings["beta"].mean())) > 0.01  # held subset is NOT zero-mean

    # closed form for the single-slab projection: sum(w) moves by -(b'w / ||b||^2) * sum(b)
    leaked = factor_budget_cap(w, loadings, 0.0)
    assert abs(float(leaked.sum())) > 0.005  # >0.5% of gross drifts out of dollar neutrality
    # same order as the published qs-5cu cap_0.0 books (net exposure -0.0081/-0.0055/-0.0580)


def test_demeaned_loadings_cap_the_same_exposure_without_moving_sum_w() -> None:
    # The fix: demean the loading column over the projected universe (the box analogue of
    # `factor_neutralize(add_intercept=True)`). For a dollar-neutral book b'w == (b - mean)'w
    # exactly, so this caps the IDENTICAL exposure — it only removes the sum(w) leak.
    w, loadings = _held_subset_book()
    b = loadings["beta"]
    assert float(b @ w) == pytest.approx(float((b - b.mean()) @ w), abs=1e-15)

    out = factor_budget_cap(w, loadings, 0.0, demean=True)
    assert abs(float(out.sum())) < 1e-12  # dollar neutrality survives the projection
    assert abs(float((b - b.mean()) @ out)) < 1e-8  # and the demeaned beta exposure is capped


def test_demean_leaves_an_already_zero_mean_loading_column_alone() -> None:
    # When the caller already demeaned over the held names, `demean=True` is a no-op:
    # the flag is a guard, not a second transform.
    loadings = _loadings(9, 3, seed=3)
    loadings = loadings - loadings.mean()
    w = _tilted_book(loadings, sigmas=2.0, seed=5)
    plain = factor_budget_cap(w, loadings, 0.3)
    guarded = factor_budget_cap(w, loadings, 0.3, demean=True)
    assert np.allclose(plain.to_numpy(), guarded.to_numpy(), atol=1e-12)
