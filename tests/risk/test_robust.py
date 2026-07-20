"""Spec for the robust construction path (qs-s9g): mean-CVaR via the Rockafellar-Uryasev LP.

``mean_cvar_portfolio`` minimizes the empirical CVaR of portfolio loss over a scenario
matrix by solving the Rockafellar & Uryasev (2000) linear program with
``scipy.optimize.linprog`` (HiGHS) — a pure LP, so results are deterministic and every
constraint (budget / target return / box) must hold exactly at the solution.

The anchor test is a hand-derived 2-asset / 4-scenario example whose optimum is worked
out analytically in the comments, plus a brute-force grid check that no feasible
portfolio beats the LP.
"""

from __future__ import annotations

import itertools

import numpy as np
import pandas as pd
import pytest

from quant.risk import mean_cvar_portfolio


def _hand_scenarios() -> pd.DataFrame:
    """The hand-verifiable fixture: 2 assets, 4 equiprobable scenarios.

    With weights ``w = (t, 1 - t)`` (budget + long-only box) portfolio LOSS per
    scenario is linear in t:

        L1 =  0.05 - 0.15 t
        L2 = -0.05 + 0.25 t
        L3 = -0.02 - 0.03 t
        L4 =  0.12 - 0.07 t

    At alpha = 0.7 and S = 4 the discrete CVaR is the tail integral
    ``CVaR(t) = (1/0.3) * (0.05 * l_(3) + 0.25 * l_(4)) = (l_(3) + 5 l_(4)) / 6``
    where l_(3), l_(4) are the two largest losses. L3 < 0 always and L4 > L1 for all
    t in [0, 1] (L4 - L1 = 0.07 + 0.08 t > 0), so the two largest are among
    {L1, L2, L4} with breakpoints L2 = L1 at t = 0.25 and L2 = L4 at t = 17/32:

        t in [0, 0.25):     CVaR = (L1 + 5 L4) / 6 = (0.65 - 0.50 t) / 6   (falling)
        t in (0.25, 17/32): CVaR = (L2 + 5 L4) / 6 = (0.55 - 0.10 t) / 6   (falling)
        t in (17/32, 1]:    CVaR = (L4 + 5 L2) / 6 = (-0.13 + 1.18 t) / 6  (rising)

    Unique minimum at t* = 17/32 = 0.53125 with CVaR* = (0.55 - 0.053125) / 6
    = 0.0828125, where L2 = L4 = 0.0828125 tie as the two tail losses, so
    VaR* (= optimal zeta) = 0.0828125 as well.
    """
    return pd.DataFrame(
        {
            "A": [0.10, -0.20, 0.05, -0.05],
            "B": [-0.05, 0.05, 0.02, -0.12],
        },
        index=[f"s{i}" for i in range(1, 5)],
    )


def _empirical_cvar(losses: np.ndarray, alpha: float) -> tuple[float, float]:
    """(VaR, CVaR) of equiprobable losses via the RU function phi(z) = z + E[(L-z)+]/(1-a).

    The minimizer of phi is attained at a scenario loss, so evaluating phi on the
    scenario losses themselves gives the exact discrete CVaR and a valid VaR.
    """
    phi = np.array(
        [z + np.maximum(losses - z, 0.0).mean() / (1.0 - alpha) for z in np.sort(losses)]
    )
    k = int(np.argmin(phi))
    return float(np.sort(losses)[k]), float(phi[k])


def test_hand_computed_optimum_and_brute_force() -> None:
    scenarios = _hand_scenarios()
    w = mean_cvar_portfolio(scenarios, alpha=0.7)

    # Hand-derived optimum (see the fixture docstring for the full derivation).
    assert w["A"] == pytest.approx(17 / 32, abs=1e-6)
    assert w["B"] == pytest.approx(15 / 32, abs=1e-6)
    assert w.attrs["cvar"] == pytest.approx(0.0828125, abs=1e-6)

    # Brute force: no feasible (t, 1-t) portfolio beats the LP optimum.
    t = np.linspace(0.0, 1.0, 2_001)
    losses = -(np.outer(t, scenarios["A"]) + np.outer(1.0 - t, scenarios["B"]))  # T x S
    grid_cvar = np.array([_empirical_cvar(row, 0.7)[1] for row in losses])
    assert w.attrs["cvar"] <= grid_cvar.min() + 1e-9


def test_cvar_identity_at_optimum() -> None:
    # Definitional check: at the optimum, zeta* is the empirical VaR of the loss
    # -r_s @ w* and the objective equals the empirical CVaR — recomputed from the
    # returned weights alone, independent of LP internals.
    scenarios = _hand_scenarios()
    w = mean_cvar_portfolio(scenarios, alpha=0.7)
    losses = -(scenarios.to_numpy() @ w.to_numpy())
    var, cvar = _empirical_cvar(losses, 0.7)
    assert w.attrs["var"] == pytest.approx(var, abs=1e-6)
    assert w.attrs["cvar"] == pytest.approx(cvar, abs=1e-6)


def test_deterministic_bitwise() -> None:
    scenarios = _hand_scenarios()
    a = mean_cvar_portfolio(scenarios, alpha=0.7, target_return=-0.03)
    b = mean_cvar_portfolio(scenarios, alpha=0.7, target_return=-0.03)
    assert np.array_equal(a.to_numpy(), b.to_numpy())  # bitwise, no tolerance
    assert a.attrs == b.attrs


def _random_scenarios(seed: int = 0, n_assets: int = 3, n_scen: int = 60) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    cols = [f"A{i}" for i in range(n_assets)]
    base = rng.standard_normal((n_scen, n_assets)) * 0.02
    drift = np.linspace(-0.005, 0.01, n_assets)  # distinct expected returns
    return pd.DataFrame(base + drift, columns=cols)


def test_budget_and_box_hold_exactly() -> None:
    scenarios = _random_scenarios(seed=1)
    w = mean_cvar_portfolio(scenarios, alpha=0.9)
    assert float(w.sum()) == pytest.approx(1.0, abs=1e-8)
    assert float(w.min()) >= -1e-8
    assert float(w.max()) <= 1.0 + 1e-8


def test_target_return_binds_and_frontier_is_monotone() -> None:
    scenarios = _random_scenarios(seed=2)
    mu = scenarios.mean()
    # Sweep required returns from the unconstrained region up to near the max
    # achievable (= best single asset under budget+box). CVaR must be non-decreasing
    # in the required return (the feasible set only shrinks).
    targets = np.linspace(float(mu.min()), float(mu.max()) - 1e-6, 8)
    cvars = []
    for r_star in targets:
        w = mean_cvar_portfolio(scenarios, alpha=0.9, target_return=float(r_star))
        assert float(mu @ w) >= r_star - 1e-8  # target-return constraint honored
        assert float(w.sum()) == pytest.approx(1.0, abs=1e-8)
        cvars.append(float(w.attrs["cvar"]))
    assert all(b - a >= -1e-9 for a, b in itertools.pairwise(cvars))
    assert cvars[-1] > cvars[0]  # the constraint actually binds somewhere


def test_infeasible_target_return_raises() -> None:
    scenarios = _random_scenarios(seed=3)
    impossible = float(scenarios.mean().max()) + 1.0  # far above any achievable mu' w
    with pytest.raises(ValueError, match=r"[Ii]nfeasible"):
        mean_cvar_portfolio(scenarios, alpha=0.9, target_return=impossible)


def test_dollar_neutral_flag() -> None:
    scenarios = _random_scenarios(seed=4)
    mu = scenarios.mean()
    w = mean_cvar_portfolio(
        scenarios,
        alpha=0.9,
        target_return=0.002,
        dollar_neutral=True,
        bounds=(-1.0, 1.0),
    )
    assert float(w.sum()) == pytest.approx(0.0, abs=1e-8)
    assert float(mu @ w) >= 0.002 - 1e-8
    assert float(w.abs().max()) <= 1.0 + 1e-8


def test_input_validation() -> None:
    scenarios = _hand_scenarios()
    with pytest.raises(ValueError, match="alpha"):
        mean_cvar_portfolio(scenarios, alpha=1.0)
    with pytest.raises(ValueError, match="empty"):
        mean_cvar_portfolio(scenarios.iloc[:0])
    bad = scenarios.copy()
    bad.iloc[0, 0] = np.nan
    with pytest.raises(ValueError, match="NaN"):
        mean_cvar_portfolio(bad)
