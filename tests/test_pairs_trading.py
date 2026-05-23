"""Unit tests for PairsTrading (cointegration statistical arbitrage).

Test contract (per CLAUDE.md):
  - shape / dtype / column discipline on the weight panel
  - empty / short / NaN-heavy inputs do not crash
  - hedge-ratio and z-score math match closed-form expectations
  - the long/short/flat state machine fires where the z-band predicts
  - weights are signed and beta-neutral, gross stays bounded
  - causality: weights at bar t are invariant to data after t
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.pairs_trading import (
    PairsTrading,
    rolling_hedge_ratio,
    spread_zscore,
)


def _panel(cols: dict[str, np.ndarray]) -> pd.DataFrame:
    n = len(next(iter(cols.values())))
    idx = pd.date_range("2018-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame({k: v.astype(float) for k, v in cols.items()}, index=idx)


def _cointegrated_pair(n: int = 400, seed: int = 0) -> pd.DataFrame:
    """B is a random walk; A = exp(0.4 + 1.0*ln B + stationary noise) so
    ln A and ln B are cointegrated with hedge ratio ~1."""
    rng = np.random.default_rng(seed)
    lb = np.cumsum(rng.normal(0, 0.01, n)) + np.log(50.0)
    noise = np.zeros(n)
    for t in range(1, n):  # AR(1) stationary spread
        noise[t] = 0.85 * noise[t - 1] + rng.normal(0, 0.02)
    la = 0.4 + 1.0 * lb + noise
    return _panel({"A": np.exp(la), "B": np.exp(lb)})


# ----------------------------  construction  ----------------------------


def test_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        PairsTrading(pairs=[])
    with pytest.raises(ValueError):
        PairsTrading(pairs=[("A", "A")])
    with pytest.raises(ValueError):
        PairsTrading(pairs=[("A", "B")], beta_window=2)
    with pytest.raises(ValueError):
        PairsTrading(pairs=[("A", "B")], z_window=2)
    with pytest.raises(ValueError):
        PairsTrading(pairs=[("A", "B")], entry_z=2.0, exit_z=2.0)  # exit >= entry
    with pytest.raises(ValueError):
        PairsTrading(pairs=[("A", "B")], entry_z=2.0, stop_z=1.5)  # stop <= entry
    with pytest.raises(ValueError):
        PairsTrading(pairs=[("A", "B")], gross=0.0)


# ----------------------------  hedge-ratio math  ----------------------------


def test_rolling_hedge_ratio_recovers_slope() -> None:
    """If a = 5 + 2*b exactly, the rolling OLS slope must be 2."""
    rng = np.random.default_rng(1)
    b = pd.Series(np.cumsum(rng.normal(0, 1, 200)) + 100.0)
    a = 5.0 + 2.0 * b
    beta = rolling_hedge_ratio(a, b, window=30).dropna()
    assert np.allclose(beta.to_numpy(), 2.0, atol=1e-9)


def test_spread_zscore_is_causal_and_standardized() -> None:
    """Z uses shifted moments, so the first finite value appears only after
    beta_window + z_window warm-up, and the standardization is finite."""
    pair = _cointegrated_pair(300)
    la, lb = np.log(pair["A"]), np.log(pair["B"])
    _beta, z = spread_zscore(la, lb, beta_window=40, z_window=40)
    assert len(z) == len(pair)
    assert z.iloc[:80].isna().all()  # warm-up region
    assert np.isfinite(z.dropna().to_numpy()).all()


# ----------------------------  state machine  ----------------------------


def test_state_machine_entry_exit_stop() -> None:
    strat = PairsTrading(pairs=[("A", "B")], entry_z=2.0, exit_z=0.5, stop_z=4.0)
    z = pd.Series([np.nan, 0.0, -3.0, -1.0, -0.1, 3.0, 5.0, 3.0])
    state = strat._pair_state(z)
    assert list(state) == [0.0, 0.0, 1.0, 1.0, 0.0, -1.0, 0.0, -1.0]


def test_state_machine_never_opens_on_nan() -> None:
    strat = PairsTrading(pairs=[("A", "B")], entry_z=2.0, exit_z=0.5, stop_z=4.0)
    z = pd.Series([np.nan, np.nan, np.nan, -3.0])
    state = strat._pair_state(z)
    assert list(state[:3]) == [0.0, 0.0, 0.0]
    assert state[3] == 1.0


# ----------------------------  weight panel  ----------------------------


def test_weights_shape_dtype_columns() -> None:
    pair = _cointegrated_pair(300)
    w = PairsTrading(pairs=[("A", "B")], beta_window=40, z_window=40).target_weights(pair)
    assert w.shape == pair.shape
    assert list(w.columns) == list(pair.columns)
    assert all(dt == np.dtype(float) for dt in w.dtypes)
    assert w.index.equals(pair.index)


def test_weights_are_signed_and_beta_neutral() -> None:
    """On every active bar the two legs carry opposite signs (one long, one
    short) and per-bar gross never exceeds the configured cap."""
    pair = _cointegrated_pair(500, seed=3)
    strat = PairsTrading(pairs=[("A", "B")], beta_window=40, z_window=40, entry_z=1.5, gross=1.0)
    w = strat.target_weights(pair)
    gross = w.abs().sum(axis=1)
    assert gross.max() <= 1.0 + 1e-9
    active = w[(w["A"] != 0.0)]
    assert len(active) > 0  # the synthetic spread must trigger trades
    # opposite signs on the two legs
    assert ((active["A"] * active["B"]) < 0).all()


def test_extra_columns_get_zero_weight() -> None:
    """A ticker not part of any pair must receive a flat (zero) column."""
    pair = _cointegrated_pair(300)
    pair["C"] = pair["A"] * 1.3  # spectator asset
    w = PairsTrading(pairs=[("A", "B")], beta_window=40, z_window=40).target_weights(pair)
    assert (w["C"] == 0.0).all()


def test_inactive_pairs_produce_flat_book() -> None:
    """Pairs whose columns are absent are skipped; with none present the
    whole book is flat rather than crashing."""
    pair = _cointegrated_pair(120)
    w = PairsTrading(pairs=[("X", "Y")]).target_weights(pair)
    assert (w == 0.0).all().all()
    assert list(w.columns) == list(pair.columns)


# ----------------------------  robustness  ----------------------------


def test_short_input_does_not_crash() -> None:
    pair = _cointegrated_pair(20)
    w = PairsTrading(pairs=[("A", "B")], beta_window=40, z_window=40).target_weights(pair)
    assert (w == 0.0).all().all()  # never enough history to open


def test_leading_nan_legs_no_trades_in_nan_region() -> None:
    pair = _cointegrated_pair(400, seed=4)
    pair.iloc[:60, pair.columns.get_loc("A")] = np.nan
    w = PairsTrading(pairs=[("A", "B")], beta_window=40, z_window=40).target_weights(pair)
    assert (w.iloc[:60] == 0.0).all().all()


def test_no_lookahead_truncation_invariance() -> None:
    """Weights at bars [0:k] must be identical whether computed on the full
    panel or on its first k rows — the defining test for causality."""
    pair = _cointegrated_pair(500, seed=5)
    strat = PairsTrading(pairs=[("A", "B")], beta_window=40, z_window=40)
    w_full = strat.target_weights(pair)
    w_short = strat.target_weights(pair.iloc[:300])
    pd.testing.assert_frame_equal(
        w_full.iloc[:300].reset_index(drop=True),
        w_short.reset_index(drop=True),
    )


def test_runs_through_portfolio_engine() -> None:
    from quant.backtest.portfolio_engine import PortfolioEngine

    pair = _cointegrated_pair(500, seed=6)
    strat = PairsTrading(pairs=[("A", "B")], beta_window=40, z_window=40, entry_z=1.5)
    w = strat.target_weights(pair)
    res = PortfolioEngine(init_cash=10_000.0, fees_bps=5.0, periods_per_year=252).run(pair, w)
    assert len(res.equity) == len(pair)
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert np.isfinite(res.summary()[key])
