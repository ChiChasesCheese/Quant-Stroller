"""Unit tests for PairsTrading (cointegration stat-arb).

Test contract (per CLAUDE.md):
  - constructor validation
  - dtype/shape/UTC discipline; 2-column requirement
  - empty / short / NaN-heavy inputs do not crash
  - rolling hedge ratio recovers a known beta
  - the z-score state machine opens/closes where the spread logic predicts
  - signed (beta-neutral) sizing has the right signs and bounded gross
  - causality: weights at bar t are invariant to data after t (truncation)
  - smoke test through the PortfolioEngine
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.pairs_trading import PairsTrading


def _panel(a: np.ndarray, b: np.ndarray) -> pd.DataFrame:
    n = len(a)
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame({"A": a.astype(float), "B": b.astype(float)}, index=idx)


def _ou_spread(n: int, phi: float, sigma: float, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    s = np.zeros(n)
    for i in range(1, n):
        s[i] = phi * s[i - 1] + rng.normal(0, sigma)
    return s


# ------------------------------  constructor  ------------------------------


def test_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        PairsTrading(beta_window=1)
    with pytest.raises(ValueError):
        PairsTrading(z_window=1)
    with pytest.raises(ValueError):
        PairsTrading(entry_z=0.0)
    with pytest.raises(ValueError):
        PairsTrading(exit_z=-0.1)
    with pytest.raises(ValueError):
        PairsTrading(entry_z=1.0, exit_z=1.0)  # no hysteresis
    with pytest.raises(ValueError):
        PairsTrading(entry_z=2.0, stop_z=2.0)  # stop must exceed entry
    with pytest.raises(ValueError):
        PairsTrading(gross=0.0)


def test_requires_exactly_two_columns() -> None:
    n = 200
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    one = pd.DataFrame({"A": np.ones(n)}, index=idx)
    three = pd.DataFrame({"A": np.ones(n), "B": np.ones(n), "C": np.ones(n)}, index=idx)
    strat = PairsTrading()
    with pytest.raises(ValueError):
        strat.target_weights(one)
    with pytest.raises(ValueError):
        strat.target_weights(three)


# --------------------------------  shapes  ---------------------------------


def test_output_shape_and_index_match_input() -> None:
    rng = np.random.default_rng(0)
    a = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, 300)))
    b = 0.5 * a + rng.normal(0, 1, 300)
    close = _panel(a, b)
    w = PairsTrading(beta_window=60, z_window=60).target_weights(close)
    assert w.shape == close.shape
    assert list(w.columns) == list(close.columns)
    assert w.index.equals(close.index)
    assert w.to_numpy().dtype.kind == "f"


def test_short_input_is_all_flat() -> None:
    """Fewer bars than the windows → rolling stats are NaN → no positions."""
    rng = np.random.default_rng(1)
    a = 100 + np.cumsum(rng.normal(0, 1, 10))
    b = 100 + np.cumsum(rng.normal(0, 1, 10))
    w = PairsTrading(beta_window=60, z_window=60).target_weights(_panel(a, b))
    assert len(w) == 10
    assert (w == 0.0).all().all()


def test_leading_nan_does_not_crash_and_stays_flat() -> None:
    rng = np.random.default_rng(2)
    n = 400
    a = 100 + np.cumsum(rng.normal(0, 1, n))
    b = 0.8 * a + rng.normal(0, 1, n)
    a[:80] = np.nan
    b[:80] = np.nan
    w = PairsTrading(beta_window=60, z_window=60).target_weights(_panel(a, b))
    assert len(w) == n
    # No exposure anywhere inside the NaN region.
    assert (w.iloc[:80] == 0.0).all().all()


def test_nonpositive_prices_are_gated_flat() -> None:
    """Zero / negative prices have no log; those bars must not produce a trade."""
    rng = np.random.default_rng(3)
    n = 300
    a = 100 + np.cumsum(rng.normal(0, 1, n))
    b = 0.9 * a + rng.normal(0, 1, n)
    a[150] = 0.0
    a[151] = -5.0
    w = PairsTrading(beta_window=60, z_window=60).target_weights(_panel(a, b))
    assert (w.iloc[150:152] == 0.0).all().all()


# ----------------------------  known-math checks  --------------------------


def test_recovers_known_hedge_ratio() -> None:
    """If log A = c + beta * log B exactly, the rolling OLS must return beta."""
    rng = np.random.default_rng(4)
    n = 400
    log_b = np.cumsum(rng.normal(0, 0.01, n))
    beta_true = 1.7
    log_a = 0.3 + beta_true * log_b  # perfect linear relation, no noise
    a = np.exp(log_a)
    b = np.exp(log_b)
    strat = PairsTrading(beta_window=60, z_window=60)
    alpha, beta = strat._hedge_ratio(pd.Series(np.log(a)), pd.Series(np.log(b)))
    assert beta.iloc[-1] == pytest.approx(beta_true, rel=1e-6)
    assert alpha.iloc[-1] == pytest.approx(0.3, rel=1e-6, abs=1e-6)


def test_enters_long_spread_when_z_deeply_negative() -> None:
    """A spread far below its mean (z <= -entry) must open a long-spread:
    long leg A (+), short leg B (-)."""
    rng = np.random.default_rng(105)
    n = 300
    log_b = np.cumsum(rng.normal(0, 0.01, n))  # mild variation → beta well-defined
    spread = _ou_spread(n, phi=0.9, sigma=0.01, seed=5)
    # Drive the last bars to a deep negative spread excursion.
    spread[-5:] = -0.10
    log_a = 1.2 * log_b + spread
    a = np.exp(log_a) * 100
    b = np.exp(log_b) * 100
    strat = PairsTrading(beta_window=60, z_window=60, entry_z=2.0, exit_z=0.5)
    w = strat.target_weights(_panel(a, b))
    last = w.iloc[-1]
    assert last["A"] > 0  # long the cheap leg
    assert last["B"] < 0  # short the hedge leg


def test_short_spread_is_mirror_of_long() -> None:
    """A deep positive excursion must open the opposite (short-spread) book."""
    rng = np.random.default_rng(106)
    n = 300
    log_b = np.cumsum(rng.normal(0, 0.01, n))
    spread = _ou_spread(n, phi=0.9, sigma=0.01, seed=6)
    spread[-5:] = 0.10
    log_a = 1.0 * log_b + spread
    a = np.exp(log_a) * 100
    b = np.exp(log_b) * 100
    strat = PairsTrading(beta_window=60, z_window=60, entry_z=2.0, exit_z=0.5)
    last = strat.target_weights(_panel(a, b)).iloc[-1]
    assert last["A"] < 0
    assert last["B"] > 0


def test_gross_exposure_bounded() -> None:
    rng = np.random.default_rng(7)
    n = 600
    log_b = np.cumsum(rng.normal(0, 0.01, n))
    log_a = 1.3 * log_b + _ou_spread(n, 0.95, 0.02, 8)
    a = np.exp(log_a) * 100
    b = np.exp(log_b) * 100
    g = 0.8
    w = PairsTrading(beta_window=60, z_window=60, gross=g).target_weights(_panel(a, b))
    gross = w.abs().sum(axis=1)
    # Either flat (0) or right at the gross budget; never above it.
    assert gross.max() <= g + 1e-9
    active = gross[gross > 0].to_numpy()
    assert active.size > 0
    assert np.allclose(active, g)


def test_negative_beta_pair_stays_flat() -> None:
    """If the legs move *opposite* (beta < 0), the pair is not hedgeable here
    and the strategy must refuse to trade it."""
    rng = np.random.default_rng(9)
    n = 400
    log_b = np.cumsum(rng.normal(0, 0.01, n))
    log_a = -1.0 * log_b + _ou_spread(n, 0.9, 0.01, 10)  # negative relation
    a = np.exp(log_a) * 100
    b = np.exp(log_b) * 100
    w = PairsTrading(beta_window=60, z_window=60, entry_z=1.5, exit_z=0.3).target_weights(
        _panel(a, b)
    )
    assert (w == 0.0).all().all()


# ------------------------------  causality  --------------------------------


def test_no_lookahead_truncation_invariance() -> None:
    """Weights at bar t must not change when future bars are appended/removed."""
    rng = np.random.default_rng(11)
    n = 700
    log_b = np.cumsum(rng.normal(0, 0.01, n))
    log_a = 1.1 * log_b + _ou_spread(n, 0.96, 0.02, 12)
    a = np.exp(log_a) * 100
    b = np.exp(log_b) * 100
    close = _panel(a, b)
    strat = PairsTrading(beta_window=60, z_window=60, entry_z=2.0, exit_z=0.5)
    w_full = strat.target_weights(close)
    w_short = strat.target_weights(close.iloc[:480])
    pd.testing.assert_frame_equal(
        w_full.iloc[:480].reset_index(drop=True),
        w_short.reset_index(drop=True),
        check_names=False,
    )


# -------------------------------  pipeline  --------------------------------


def test_runs_under_portfolio_engine() -> None:
    from quant.backtest.portfolio_engine import PortfolioEngine

    rng = np.random.default_rng(13)
    n = 800
    log_b = np.cumsum(rng.normal(0, 0.01, n))
    log_a = 1.2 * log_b + _ou_spread(n, 0.96, 0.02, 14)
    a = np.exp(log_a) * 100
    b = np.exp(log_b) * 100
    close = _panel(a, b)
    strat = PairsTrading(beta_window=60, z_window=60, entry_z=2.0, exit_z=0.5)
    w = strat.target_weights(close)
    res = PortfolioEngine(init_cash=10_000.0, fees_bps=5.0, periods_per_year=252).run(close, w)
    assert len(res.equity) == n
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert np.isfinite(res.summary()[key])
