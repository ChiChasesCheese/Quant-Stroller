"""Circular block-bootstrap Sharpe CI (qs-qst) — report helper, not a kill gate.

Hermetic: seeded RNG only. Closed-form DSR/PSR remain the production gate SoT;
this PoC only widens uncertainty reporting for research notes.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.experiment.tsbootstrap import (
    BootstrapSharpeCI,
    bootstrap_sharpe_ci,
    note_vs_closed_form_dsr,
)


def _iid_returns(
    n: int = 500, *, mu: float = 0.001, sigma: float = 0.01, seed: int = 0
) -> pd.Series:
    rng = np.random.default_rng(seed)
    return pd.Series(rng.normal(mu, sigma, n), name="r")


def test_module_docstring_says_not_a_kill_gate() -> None:
    import quant.experiment.tsbootstrap as mod

    assert "not" in mod.__doc__.lower()
    assert "kill gate" in mod.__doc__.lower() or "kill-gate" in mod.__doc__.lower()


def test_bootstrap_sharpe_ci_is_seeded_hermetic() -> None:
    r = _iid_returns(seed=7)
    a = bootstrap_sharpe_ci(r, n_boot=200, block=5, seed=42)
    b = bootstrap_sharpe_ci(r, n_boot=200, block=5, seed=42)
    assert isinstance(a, BootstrapSharpeCI)
    assert a.ci_low == b.ci_low
    assert a.ci_high == b.ci_high
    assert a.observed_sharpe == b.observed_sharpe


def test_bootstrap_sharpe_ci_changes_with_seed() -> None:
    r = _iid_returns(seed=7)
    a = bootstrap_sharpe_ci(r, n_boot=200, block=5, seed=1)
    b = bootstrap_sharpe_ci(r, n_boot=200, block=5, seed=2)
    assert (a.ci_low, a.ci_high) != (b.ci_low, b.ci_high)


def test_bootstrap_sharpe_ci_brackets_observed_for_iid_positive_drift() -> None:
    r = _iid_returns(n=800, mu=0.0015, sigma=0.01, seed=3)
    out = bootstrap_sharpe_ci(r, n_boot=500, block=1, seed=0, level=0.95)
    assert out.n_obs == 800
    assert out.n_boot == 500
    assert out.block == 1
    assert out.level == 0.95
    assert out.ci_low <= out.observed_sharpe <= out.ci_high
    # Positive drift + enough obs → 95% CI should not sit entirely below zero.
    assert out.ci_high > 0.0


def test_bootstrap_sharpe_ci_block_must_be_positive() -> None:
    r = _iid_returns(n=50)
    try:
        bootstrap_sharpe_ci(r, block=0, seed=0)
    except ValueError as e:
        assert "block" in str(e).lower()
    else:
        raise AssertionError("expected ValueError for block < 1")


def test_bootstrap_sharpe_ci_degenerate_constant_series() -> None:
    r = pd.Series(np.full(40, 0.001))
    out = bootstrap_sharpe_ci(r, n_boot=50, seed=0)
    assert np.isnan(out.observed_sharpe)
    assert np.isnan(out.ci_low) and np.isnan(out.ci_high)


def test_note_vs_closed_form_dsr_is_report_only() -> None:
    r = _iid_returns(n=400, mu=0.001, sigma=0.01, seed=11)
    note = note_vs_closed_form_dsr(r, n_boot=100, block=3, seed=0, n_trials=1)
    assert "bootstrap" in note
    assert "closed_form" in note
    assert "disclaimer" in note
    assert "kill" in note["disclaimer"].lower()
    boot = note["bootstrap"]
    assert "ci_low" in boot and "ci_high" in boot and "observed_sharpe" in boot
    cf = note["closed_form"]
    assert "psr" in cf
    # Must not look like a gate verdict.
    assert "verdict" not in note
    assert "pass" not in note
    assert "reject" not in note
