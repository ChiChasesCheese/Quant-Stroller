"""Spec for multi-factor neutralization (Citadel-PRD F1, the construct= hook).

"We're not taking beta ... idiosyncratic winners and losers" (Citadel). Neutralization
strips a signal's / a book's exposure to chosen factors, leaving only the orthogonal
(idiosyncratic) part. The math is a per-date cross-sectional OLS residual: ``e = y - X(X'X)^-1
X'y`` is orthogonal to every column of the design ``X`` — so a neutralized book has *exactly*
zero net exposure to each factor (and, with an intercept, zero net dollar exposure).

``factor_neutralize`` packages that as a ``construct=``-compatible hook
(``(weights, bundle) -> weights``) so it drops straight into ``run_experiment`` and is
checked for lookahead by the truncation gate — it composes with the signal exactly like the
market-structure constructor does.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.data.quality import Severity
from quant.experiment.harness import run_experiment
from quant.risk.neutralize import factor_neutralize, neutralize_panel


def _panels(seed: int = 0, n_names: int = 60, n_dates: int = 40):
    """Two constant-per-name factor exposures + a returns-shaped weight grid."""
    rng = np.random.default_rng(seed)
    names = [f"N{i:02d}" for i in range(n_names)]
    dates = pd.date_range("2020-01-01", periods=n_dates, freq="B", tz="UTC")
    f0 = rng.uniform(0.5, 1.5, n_names)
    f1 = rng.uniform(-1.0, 1.0, n_names)
    exposures = {
        "f0": pd.DataFrame(np.tile(f0, (n_dates, 1)), index=dates, columns=names),
        "f1": pd.DataFrame(np.tile(f1, (n_dates, 1)), index=dates, columns=names),
    }
    return names, dates, exposures


def test_neutralize_panel_rejects_empty_exposures() -> None:
    _, _, exposures = _panels()
    with pytest.raises(ValueError, match="need at least one factor"):
        neutralize_panel(exposures["f0"], {})


def test_neutralize_panel_removes_a_factor_against_itself() -> None:
    _, _, exposures = _panels()
    resid = neutralize_panel(exposures["f0"], exposures)
    # regressing the factor grid on itself leaves ~0.
    assert np.allclose(resid.to_numpy(), 0.0, atol=1e-9)


def test_neutralize_panel_strips_multi_factor_span() -> None:
    names, dates, exposures = _panels(seed=1)
    rng = np.random.default_rng(2)
    f0 = exposures["f0"]
    f1 = exposures["f1"]
    noise = pd.DataFrame(rng.standard_normal((len(dates), len(names))), index=dates, columns=names)
    signal = 2.0 * f0 + 3.0 * f1 + noise  # a signal that is mostly a factor bet

    resid = neutralize_panel(signal, exposures)
    # residual is cross-sectionally orthogonal to both factors on every date.
    for f in ("f0", "f1"):
        dot = (resid * exposures[f]).sum(axis=1)
        assert np.allclose(dot.to_numpy(), 0.0, atol=1e-8)


def test_factor_neutralize_makes_book_factor_neutral() -> None:
    names, dates, exposures = _panels(seed=3)
    rng = np.random.default_rng(4)
    weights = pd.DataFrame(
        rng.standard_normal((len(dates), len(names))), index=dates, columns=names
    )

    construct = factor_neutralize(exposures)
    book = construct(weights, {"close": weights})

    # net exposure to each factor is exactly zero per date (OLS residual orthogonality).
    for f in ("f0", "f1"):
        net = (book * exposures[f]).sum(axis=1)
        assert np.allclose(net.to_numpy(), 0.0, atol=1e-8)
    # with the default intercept, the book is also dollar-neutral (sum of weights ~ 0).
    assert np.allclose(book.sum(axis=1).to_numpy(), 0.0, atol=1e-8)


def test_factor_neutralize_without_intercept_is_not_dollar_neutral() -> None:
    names, dates, exposures = _panels(seed=5)
    rng = np.random.default_rng(6)
    weights = pd.DataFrame(
        rng.standard_normal((len(dates), len(names))) + 0.5, index=dates, columns=names
    )
    construct = factor_neutralize(exposures, add_intercept=False)
    book = construct(weights, {"close": weights})
    # still factor-neutral ...
    net = (book * exposures["f0"]).sum(axis=1)
    assert np.allclose(net.to_numpy(), 0.0, atol=1e-8)
    # ... but not forced to dollar-neutral (net dollar can be non-zero).
    assert np.abs(book.sum(axis=1)).max() > 1e-6


def test_factor_neutralize_returns_construct_signature() -> None:
    _, _, exposures = _panels(seed=7)
    construct = factor_neutralize(exposures)
    assert callable(construct)
    w = exposures["f0"] * 0.0 + 1.0
    out = construct(w, {})
    assert isinstance(out, pd.DataFrame)
    assert list(out.columns) == list(w.columns)
    assert list(out.index) == list(w.index)


def test_factor_neutralize_composes_with_run_experiment(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # The whole point of the ConstructFn shape: it drops into the gated chokepoint and the
    # truncation gate vets the COMPOSED signal for lookahead. Prove it runs end-to-end on a
    # synthetic (network-free) panel and does not trip the lookahead gate.
    rng = np.random.default_rng(11)
    n_names, n_dates = 30, 320
    names = [f"N{i:02d}" for i in range(n_names)]
    dates = pd.date_range("2018-01-01", periods=n_dates, freq="B", tz="UTC")
    steps = rng.standard_normal((n_dates, n_names)) * 0.01
    close = pd.DataFrame(100.0 * np.exp(np.cumsum(steps, axis=0)), index=dates, columns=names)
    bundle = {"close": close}

    # Causal price-derived exposures (known at t): a trend factor and a vol factor.
    exposures = {
        "trend": close.pct_change(60, fill_method=None),
        "vol": close.pct_change(fill_method=None).rolling(20).std(),
    }

    def momentum(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        mom = b["close"].pct_change(20, fill_method=None)
        hi = mom.rank(axis=1, ascending=False) <= 6
        lo = mom.rank(axis=1, ascending=True) <= 6
        return (hi.astype(float) - lo.astype(float)) / 6.0  # dollar-neutral L/S

    result = run_experiment(
        momentum,
        bundle,
        family="test_neutralize",
        lookback=60,
        holding=20,
        n_trials=3,
        ledger_root=tmp_path,
        construct=factor_neutralize(exposures),
    )
    assert result.verdict in {"PASS", "REJECT"}
    # the causal hook must not trip the lookahead gate.
    trunc = [g for g in result.gates if g.name == "truncation_invariance"]
    assert trunc and all(g.severity is not Severity.FAIL for g in trunc)


def test_neutralize_panel_handles_missing_names() -> None:
    names, dates, exposures = _panels(seed=8)
    rng = np.random.default_rng(9)
    signal = pd.DataFrame(rng.standard_normal((len(dates), len(names))), index=dates, columns=names)
    signal.iloc[:, 0] = np.nan  # one name never has a signal
    resid = neutralize_panel(signal, exposures)
    # missing name stays NaN; the rest are finite and orthogonal to the factors.
    assert resid.iloc[:, 0].isna().all()
    dot = (resid.iloc[:, 1:] * exposures["f0"].iloc[:, 1:]).sum(axis=1)
    assert np.all(np.isfinite(dot.to_numpy()))
    assert np.allclose(dot.to_numpy(), 0.0, atol=1e-8)
