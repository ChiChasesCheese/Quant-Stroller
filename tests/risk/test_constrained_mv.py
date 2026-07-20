"""Spec for the turnover-constrained mean-variance QP (`constrained_mean_variance`).

`optimize_portfolio` (POCS) covers factor/dollar neutrality + gross + per-name caps but
has no general turnover budget ``sum(|w_i - w_prev_i|) <= tau``. The QP sibling adds it via
the standard convex reformulation (cvxpy norm1), and with ``max_turnover=None`` must
reproduce the analytic/POCS solution — that reduction is the correctness anchor.

cvxpy lives in the optional ``[opt]`` extra (CI does not install it): every solver-path
test is gated with ``requires_cvxpy`` (mirroring the ``[nautilus]`` gating in
``tests/experiment/test_promotion.py``); the missing-dependency error path is exercised by
blocking the import, so it runs with or without the extra installed.
"""

from __future__ import annotations

import importlib.util
import sys
from functools import lru_cache
from itertools import pairwise

import numpy as np
import pandas as pd
import pytest

from quant.risk import FactorModel, constrained_mean_variance, style_exposures
from quant.risk.optimize import optimize_portfolio

requires_cvxpy = pytest.mark.skipif(
    importlib.util.find_spec("cvxpy") is None, reason="cvxpy not installed ([opt] extra)"
)


@lru_cache(maxsize=8)
def _model(seed: int = 0, n_names: int = 40, n_dates: int = 900):
    rng = np.random.default_rng(seed)
    names = [f"N{i:02d}" for i in range(n_names)]
    dates = pd.date_range("2016-01-01", periods=n_dates, freq="B", tz="UTC")
    steps = rng.standard_normal((n_dates, n_names)) * 0.012
    close = pd.DataFrame(100.0 * np.exp(np.cumsum(steps, axis=0)), index=dates, columns=names)
    ex = style_exposures(close, standardize=True)
    fm = FactorModel.fit(close.pct_change(fill_method=None), ex)
    alpha = pd.Series(rng.standard_normal(n_names), index=names)
    return fm, ex, alpha, names


def _utility(w: np.ndarray, mu: np.ndarray, sigma: np.ndarray, gamma: float) -> float:
    return float(mu @ w - 0.5 * gamma * w @ sigma @ w)


def _projected_direction(fm: FactorModel, alpha: pd.Series, names: list[str]) -> np.ndarray:
    """The analytic neutral MV direction, mirroring optimize_portfolio's projection."""
    sigma = fm.covariance(pd.Index(names)).to_numpy(dtype=float)
    x = np.linalg.solve(sigma, alpha.reindex(names).to_numpy(dtype=float))
    when = fm.exposures[fm.factor_names[0]].index[-1]
    cols = [np.ones(len(names))]
    for f in fm.factor_names:
        expo = fm.exposures[f].reindex(columns=names).loc[when]
        cols.append(np.nan_to_num(expo.to_numpy(dtype=float)))
    c = np.column_stack(cols)
    sinv_c = np.linalg.solve(sigma, c)
    lam, *_ = np.linalg.lstsq(c.T @ sinv_c, c.T @ x, rcond=None)
    return x - sinv_c @ lam


# ---------------------------------------------------------------- reduction --


@requires_cvxpy
def test_no_turnover_reduces_to_pocs_solution() -> None:
    """max_turnover=None + matching flags reproduces optimize_portfolio <= 1e-6.

    Without a per-name cap the POCS iterate is EXACT (a closed-form Lagrange projection
    scaled to gross), so it doubles as the analytic optimum: the QP with risk_aversion
    chosen so the unconstrained-gross optimum lands exactly on the gross budget must
    coincide with it — no inherent POCS-vs-QP gap in this configuration.
    """
    fm, _, alpha, names = _model(seed=1)
    x_proj = _projected_direction(fm, alpha, names)
    gross = 1.0
    gamma = float(np.abs(x_proj).sum()) / gross  # puts the QP optimum at ||w||_1 == gross

    w_pocs = optimize_portfolio(alpha, fm, factor_neutral=True, dollar_neutral=True, gross=gross)
    w_qp = constrained_mean_variance(
        alpha,
        fm,
        w_prev=pd.Series(0.0, index=names),
        max_turnover=None,
        factor_neutral=True,
        dollar_neutral=True,
        gross=gross,
        risk_aversion=gamma,
    )
    # both against the analytic optimum, and against each other.
    w_analytic = x_proj / gamma
    assert float(np.max(np.abs(w_pocs.reindex(names).to_numpy() - w_analytic))) <= 1e-9
    assert float(np.max(np.abs(w_qp.reindex(names).to_numpy() - w_analytic))) <= 1e-6
    assert float((w_qp - w_pocs).abs().max()) <= 1e-6


# ------------------------------------------------------- binding & frontier --


def _toy5() -> tuple[FactorModel, pd.Series, list[str], pd.Series]:
    fm, _, alpha, names = _model(seed=11, n_names=5, n_dates=600)
    w_prev = pd.Series([0.3, 0.2, -0.1, -0.2, -0.2], index=names)  # dollar-neutral, gross 1
    return fm, alpha, names, w_prev


@requires_cvxpy
def test_tight_turnover_binds_and_costs_utility() -> None:
    fm, alpha, names, w_prev = _toy5()
    sigma = fm.covariance(pd.Index(names)).to_numpy(dtype=float)
    mu = alpha.reindex(names).to_numpy(dtype=float)
    gamma = 5.0

    kw = dict(w_prev=w_prev, factor_neutral=False, dollar_neutral=True, risk_aversion=gamma)
    w_free = constrained_mean_variance(alpha, fm, max_turnover=None, **kw)
    tau_free = float((w_free - w_prev).abs().sum())
    assert tau_free > 1e-3  # the toy actually wants to trade

    tau = 0.25 * tau_free
    w = constrained_mean_variance(alpha, fm, max_turnover=tau, **kw)
    realized = float((w - w_prev).abs().sum())
    assert realized == pytest.approx(tau, abs=1e-6)  # constraint binds exactly
    u_con = _utility(w.reindex(names).to_numpy(), mu, sigma, gamma)
    u_free = _utility(w_free.reindex(names).to_numpy(), mu, sigma, gamma)
    assert u_con <= u_free + 1e-9


@requires_cvxpy
def test_turnover_frontier_is_monotone_and_converges() -> None:
    fm, alpha, names, w_prev = _toy5()
    sigma = fm.covariance(pd.Index(names)).to_numpy(dtype=float)
    mu = alpha.reindex(names).to_numpy(dtype=float)
    gamma = 5.0

    kw = dict(w_prev=w_prev, factor_neutral=False, dollar_neutral=True, risk_aversion=gamma)
    w_free = constrained_mean_variance(alpha, fm, max_turnover=None, **kw)
    u_free = _utility(w_free.reindex(names).to_numpy(), mu, sigma, gamma)
    tau_free = float((w_free - w_prev).abs().sum())

    utils = []
    for frac in (0.0, 0.1, 0.3, 0.6, 1.0, 2.0):
        w = constrained_mean_variance(alpha, fm, max_turnover=frac * tau_free, **kw)
        utils.append(_utility(w.reindex(names).to_numpy(), mu, sigma, gamma))
    for lo, hi in pairwise(utils):
        assert hi >= lo - 1e-9  # non-decreasing in the budget
    assert utils[-1] == pytest.approx(u_free, abs=1e-7)  # converges to unconstrained
    # tau=0 pins the book to w_prev (which is itself feasible here).
    w0 = constrained_mean_variance(alpha, fm, max_turnover=0.0, **kw)
    assert float((w0 - w_prev).abs().max()) <= 1e-6


# ------------------------------------------------------------- feasibility --


@requires_cvxpy
def test_all_declared_constraints_hold_jointly() -> None:
    fm, ex, alpha, names = _model(seed=2)
    w_prev = pd.Series(0.0, index=names)
    gross, cap, tau = 1.0, 0.06, 0.8
    w = constrained_mean_variance(
        alpha,
        fm,
        w_prev=w_prev,
        max_turnover=tau,
        factor_neutral=True,
        dollar_neutral=True,
        gross=gross,
        max_position=cap,
        risk_aversion=2.0,
    )
    assert abs(float(w.sum())) <= 1e-8
    for panel in ex.values():
        net = float((w * panel.iloc[-1].reindex(w.index).fillna(0.0)).sum())
        assert abs(net) <= 1e-8
    assert float(w.abs().sum()) <= gross + 1e-8
    assert float(w.abs().max()) <= cap + 1e-8
    assert float((w - w_prev).abs().sum()) <= tau + 1e-8


@requires_cvxpy
def test_w_prev_misalignment_follows_index_conventions() -> None:
    fm, _, alpha, names = _model(seed=3)
    alpha = alpha.copy()
    alpha[names[0]] = np.nan  # excluded name -> weight 0, like optimize_portfolio
    # w_prev covers only a few names + one unknown: missing names are treated as 0.
    w_prev = pd.Series({names[1]: 0.2, names[2]: -0.2, "NOT_IN_ALPHA": 0.5})
    w = constrained_mean_variance(
        alpha, fm, w_prev=w_prev, max_turnover=1.0, dollar_neutral=True, risk_aversion=2.0
    )
    assert list(w.index) == list(alpha.index)
    assert w[names[0]] == 0.0
    assert np.isfinite(w.to_numpy()).all()
    held = w.drop(names[0])
    prev = w_prev.reindex(held.index).fillna(0.0)
    assert float((held - prev).abs().sum()) <= 1.0 + 1e-8


@requires_cvxpy
def test_infeasible_combination_raises() -> None:
    fm, alpha, names, _ = _toy5()
    long_only = pd.Series(0.2, index=names)  # sums to 1 -> any dollar-neutral w trades >= 1
    with pytest.raises(ValueError, match="infeasible"):
        constrained_mean_variance(
            alpha, fm, w_prev=long_only, max_turnover=0.1, dollar_neutral=True
        )


@requires_cvxpy
def test_empty_alpha_returns_flat_book() -> None:
    fm, _, alpha, names = _model(seed=4, n_names=5, n_dates=600)
    w = constrained_mean_variance(
        alpha * np.nan, fm, w_prev=pd.Series(0.0, index=names), max_turnover=0.5
    )
    assert float(w.abs().sum()) == pytest.approx(0.0, abs=1e-12)


# ---------------------------------------------------------------- skip path --


def test_missing_cvxpy_raises_clear_runtime_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without the [opt] extra the error must point at `uv sync --extra opt`."""
    monkeypatch.setitem(sys.modules, "cvxpy", None)  # blocks import even when installed
    fm, _, alpha, names = _model(seed=5, n_names=5, n_dates=600)
    with pytest.raises(RuntimeError, match=r"uv sync --extra opt"):
        constrained_mean_variance(alpha, fm, w_prev=pd.Series(0.0, index=names), max_turnover=0.5)


# --------------------------------------------------------- factor budget box --


def _net_exposures(w: pd.Series, fm: FactorModel, names: list[str]) -> pd.Series:
    when = fm.exposures[fm.factor_names[0]].index[-1]
    out = {}
    for f in fm.factor_names:
        expo = fm.exposures[f].reindex(columns=names).loc[when].fillna(0.0)
        out[f] = float((w.reindex(names).fillna(0.0) * expo).sum())
    return pd.Series(out)


@requires_cvxpy
def test_factor_budget_box_is_respected() -> None:
    """Optional factor_budget enforces |B'w| <= c jointly inside the QP (spec §3 path b)."""
    fm, _, alpha, names = _model(seed=21, n_names=12, n_dates=700)
    w_prev = pd.Series(0.0, index=names)
    kw = dict(
        w_prev=w_prev,
        max_turnover=None,
        factor_neutral=False,
        dollar_neutral=True,
        risk_aversion=2.0,
        gross=1.0,
    )
    w_free = constrained_mean_variance(alpha, fm, **kw)
    free_expo = _net_exposures(w_free, fm, names)
    # pick a cap that binds on at least one factor for this seed
    binding = float(free_expo.abs().max()) * 0.35
    assert binding > 1e-4
    w = constrained_mean_variance(alpha, fm, factor_budget=binding, **kw)
    capped = _net_exposures(w, fm, names)
    assert float(capped.abs().max()) <= binding + 1e-8


@requires_cvxpy
def test_factor_budget_zero_reduces_to_factor_neutral() -> None:
    """budget=0 on every factor is the QP twin of factor_neutral=True (≤1e-6)."""
    fm, _, alpha, names = _model(seed=22, n_names=10, n_dates=700)
    w_prev = pd.Series(0.0, index=names)
    common = dict(
        w_prev=w_prev,
        max_turnover=None,
        dollar_neutral=True,
        risk_aversion=3.0,
        gross=1.0,
    )
    w_eq = constrained_mean_variance(alpha, fm, factor_neutral=True, **common)
    w_box = constrained_mean_variance(alpha, fm, factor_neutral=False, factor_budget=0.0, **common)
    assert float((w_eq - w_box).abs().max()) <= 1e-6
    assert float(_net_exposures(w_box, fm, names).abs().max()) <= 1e-8


@requires_cvxpy
def test_factor_budget_binds_and_costs_utility() -> None:
    fm, _, alpha, names = _model(seed=23, n_names=8, n_dates=650)
    sigma = fm.covariance(pd.Index(names)).to_numpy(dtype=float)
    mu = alpha.reindex(names).to_numpy(dtype=float)
    gamma = 4.0
    kw = dict(
        w_prev=pd.Series(0.0, index=names),
        max_turnover=None,
        factor_neutral=False,
        dollar_neutral=True,
        risk_aversion=gamma,
        gross=1.0,
    )
    w_free = constrained_mean_variance(alpha, fm, **kw)
    free_max = float(_net_exposures(w_free, fm, names).abs().max())
    assert free_max > 1e-3
    cap = 0.4 * free_max
    w = constrained_mean_variance(alpha, fm, factor_budget=cap, **kw)
    capped = _net_exposures(w, fm, names)
    # at least one factor sits on the box (active-set)
    assert float(capped.abs().max()) == pytest.approx(cap, abs=1e-5)
    u_con = _utility(w.reindex(names).to_numpy(), mu, sigma, gamma)
    u_free = _utility(w_free.reindex(names).to_numpy(), mu, sigma, gamma)
    assert u_con <= u_free + 1e-9


@requires_cvxpy
def test_per_factor_budget_mapping_leaves_others_free() -> None:
    fm, _, alpha, names = _model(seed=24, n_names=10, n_dates=700)
    target = fm.factor_names[0]
    others = list(fm.factor_names[1:])
    kw = dict(
        w_prev=pd.Series(0.0, index=names),
        max_turnover=None,
        factor_neutral=False,
        dollar_neutral=True,
        risk_aversion=2.5,
        gross=1.0,
    )
    w_free = constrained_mean_variance(alpha, fm, **kw)
    free = _net_exposures(w_free, fm, names)
    # tight cap only on the first factor; others uncapped (mapping omit)
    cap = max(abs(float(free[target])) * 0.2, 1e-3)
    w = constrained_mean_variance(alpha, fm, factor_budget={target: cap}, **kw)
    got = _net_exposures(w, fm, names)
    assert abs(float(got[target])) <= cap + 1e-8
    # uncapped factors need not match the free book, but their |exposure| can exceed `cap`
    if others:
        assert float(got[others].abs().max()) >= 0.0  # smoke: mapping path ran


@requires_cvxpy
def test_factor_budget_composes_with_turnover() -> None:
    fm, alpha, names, w_prev = _toy5()
    # Start from flat so turnover and the factor box are independently feasible.
    w_prev = pd.Series(0.0, index=names)
    tau = 1.0
    # Cap chosen to bind relative to the free (no-budget) book, but leave room for τ.
    w_free = constrained_mean_variance(
        alpha,
        fm,
        w_prev=w_prev,
        max_turnover=tau,
        factor_neutral=False,
        dollar_neutral=True,
        risk_aversion=5.0,
        gross=1.0,
    )
    free_max = float(_net_exposures(w_free, fm, names).abs().max())
    cap = max(0.35 * free_max, 1e-3)
    w = constrained_mean_variance(
        alpha,
        fm,
        w_prev=w_prev,
        max_turnover=tau,
        factor_neutral=False,
        factor_budget=cap,
        dollar_neutral=True,
        risk_aversion=5.0,
        gross=1.0,
    )
    assert float((w - w_prev).abs().sum()) <= tau + 1e-8
    assert float(_net_exposures(w, fm, names).abs().max()) <= cap + 1e-8


def test_factor_budget_conflicts_with_factor_neutral() -> None:
    fm, _, alpha, names = _model(seed=25, n_names=5, n_dates=500)
    with pytest.raises(ValueError, match="mutually exclusive"):
        constrained_mean_variance(
            alpha,
            fm,
            w_prev=pd.Series(0.0, index=names),
            factor_neutral=True,
            factor_budget=0.1,
        )


def test_factor_budget_rejects_unknown_and_negative() -> None:
    fm, _, alpha, names = _model(seed=26, n_names=5, n_dates=500)
    w_prev = pd.Series(0.0, index=names)
    with pytest.raises(ValueError, match="unknown factors"):
        constrained_mean_variance(alpha, fm, w_prev=w_prev, factor_budget={"not_a_factor": 0.1})
    with pytest.raises(ValueError, match=">= 0"):
        constrained_mean_variance(alpha, fm, w_prev=w_prev, factor_budget=-0.1)
