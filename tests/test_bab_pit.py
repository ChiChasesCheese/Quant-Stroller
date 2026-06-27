"""Unit spec for the BAB-PIT research harness (research/bab_pit.py).

Network is never touched: every panel here is synthetic. Tests cover the beta
estimator (known-beta recovery + strict-causality / look-ahead counterexample),
the beta-neutral long-short weight construction, NaN / insufficient-breadth
handling, and the bad-tick winsorization in the panel loader.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from research import bab_pit


def _panel(n: int = 600, seed: int = 0) -> tuple[pd.DataFrame, pd.Series]:
    """Synthetic return panel: asset i has true beta (i+1)/2 vs the market."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2010-01-01", periods=n, freq="B", tz="UTC")
    mkt = pd.Series(rng.normal(0.0, 0.01, n), index=idx)
    cols = {}
    for i in range(6):
        beta = (i + 1) / 2.0
        cols[f"A{i}"] = beta * mkt + pd.Series(rng.normal(0.0, 0.001, n), index=idx)
    return pd.DataFrame(cols), mkt


def test_beta_panel_recovers_known_beta() -> None:
    ret, mkt = _panel()
    betas = bab_pit.beta_panel(ret, mkt, 252, 252, shrink=1.0)
    last = betas.iloc[-1]
    for i in range(6):
        assert last[f"A{i}"] == pytest.approx((i + 1) / 2.0, abs=0.05)


def test_beta_panel_is_causal_truncation_invariant() -> None:
    """Look-ahead counterexample: beta on a truncated panel must equal beta on
    the full panel restricted to the same dates (rolling only looks back)."""
    ret, mkt = _panel(n=500)
    full = bab_pit.beta_panel(ret, mkt, 252, 252, 0.6)
    k = 400
    trunc = bab_pit.beta_panel(ret.iloc[:k], mkt.iloc[:k], 252, 252, 0.6)
    a = full.iloc[:k].to_numpy()
    b = trunc.to_numpy()
    mask = ~np.isnan(a) & ~np.isnan(b)
    assert mask.any()
    assert np.abs(a[mask] - b[mask]).max() < 1e-9


def test_beta_panel_rejects_bad_params() -> None:
    ret, mkt = _panel(n=300)
    with pytest.raises(ValueError):
        bab_pit.beta_panel(ret, mkt, corr_window=1)
    with pytest.raises(ValueError):
        bab_pit.beta_panel(ret, mkt, shrink=1.5)


def test_bab_weights_beta_neutral_and_signed() -> None:
    betas = pd.DataFrame(
        {f"A{i}": [0.3 + 0.3 * i] for i in range(8)},
        index=pd.DatetimeIndex(["2010-01-01"], tz="UTC"),
    )
    w = bab_pit.bab_weights(betas, min_names=4).iloc[0]
    # Low-beta names long (positive), high-beta short (negative).
    assert w["A0"] > 0 and w["A1"] > 0
    assert w["A6"] < 0 and w["A7"] < 0
    # Each leg is ex-ante beta ~1 (the BAB neutralization). Dollar notionals are
    # deliberately NOT balanced: the low-beta long leg levers up (1/beta_long > 1)
    # while the high-beta short leg levers down — that is the whole construction.
    beta_long = float((w[w > 0] * betas.iloc[0][w > 0]).sum())
    beta_short = float((-w[w < 0] * betas.iloc[0][w < 0]).sum())
    assert beta_long == pytest.approx(1.0, abs=0.05)
    assert beta_short == pytest.approx(1.0, abs=0.05)


def test_bab_weights_insufficient_breadth_is_flat() -> None:
    betas = pd.DataFrame(
        {"A": [0.5], "B": [1.5]},
        index=pd.DatetimeIndex(["2010-01-01"], tz="UTC"),
    )
    w = bab_pit.bab_weights(betas, min_names=50)
    assert (w == 0.0).all().all()


def test_bab_weights_ignores_nan_beta() -> None:
    betas = pd.DataFrame(
        {f"A{i}": [0.2 + 0.2 * i] for i in range(6)},
        index=pd.DatetimeIndex(["2010-01-01"], tz="UTC"),
    )
    betas["A2"] = np.nan
    w = bab_pit.bab_weights(betas, min_names=4).iloc[0]
    assert w["A2"] == 0.0


def test_bab_returns_executes_on_lagged_weights() -> None:
    ret, mkt = _panel(n=600)
    betas = bab_pit.beta_panel(ret, mkt, 252, 252, 0.6)
    run = bab_pit.bab_returns(betas, ret, rebalance=21, min_names=4)
    # First executed weight row is zero (shift(1) → no same-bar look-ahead).
    assert run.weights.iloc[0].abs().sum() == 0.0
    assert run.net.notna().sum() > 100
    assert run.equity.iloc[-1] > 0


def test_load_pit_panels_winsorizes_bad_ticks(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    idx = pd.date_range("2010-01-01", periods=5, freq="B", tz="America/Los_Angeles")
    # GOOD walks normally; BAD has a 100x bad tick (return = +9900%).
    close = pd.DataFrame(
        {"GOOD": [10.0, 10.1, 10.2, 10.1, 10.3], "BAD": [1.0, 1.0, 100.0, 1.0, 1.0]},
        index=idx,
    )
    close.to_parquet(tmp_path / "close.parquet")
    monkeypatch.setenv("QUANT_PIT_DIR", str(tmp_path))
    _, ret, mkt = bab_pit.load_pit_panels(clip=0.5)
    # The +9900% tick is clipped to +50%; market proxy is finite and bounded.
    assert ret.max().max() <= 0.5 + 1e-9
    assert ret.min().min() >= -0.5 - 1e-9
    assert abs(mkt).max() <= 0.5 + 1e-9
